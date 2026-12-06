"""Run the kit against your own MCP server.

A small YAML file says how to start the server and which tools change things:

    name: workshop                  # label for runs and reports
    server:
      command: python               # "python" means the interpreter running the kit
      args: [server.py]             # paths are relative to the config file's folder
    system_prompt: "You help ..."   # optional
    consequential: [book_repair]    # optional; see below
    free_text: [customer_name]      # optional, for the linter

If `consequential` is left out, every tool that is not annotated `readOnlyHint: true`
counts as consequential, which is the cautious reading of the MCP annotations.

    python -m action_testkit.target lint --config examples/workshop/testkit.yaml
    python -m action_testkit.target run --config examples/workshop/testkit.yaml \\
        --cases examples/workshop/cases --model mock

The linter reads the server's live `tools/list`. The runner plays your cases against
the server, with the same grading rules as the bundled service
(`action_testkit.rules`). The mock assistant replays each case's expected calls: it
checks your cases and server work together, not how a model behaves. Use a Claude model
for that (needs an API key, see the README).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
import yaml
from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from action_testkit.cases import Case, load_cases
from action_testkit.claude import MODELS, ClaudeModel, MissingKeyError
from action_testkit.host import Target, make_mock, run_suite
from action_testkit.lint import ERROR, format_json, format_text, lint
from action_testkit.models import Model
from action_testkit.rules import check_case
from action_testkit.runner import summarize

DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant. Use the tools provided."


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ServerSpec(_Strict):
    command: str = Field(min_length=1)
    args: list[str] = []
    env: dict[str, str] | None = None


class Config(_Strict):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    server: ServerSpec
    system_prompt: str = Field(default=DEFAULT_SYSTEM_PROMPT, min_length=1)
    consequential: list[str] | None = None
    free_text: list[str] = []


def load_config(path: Path) -> tuple[Config, Path]:
    """The validated config and the folder its relative paths start from."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config.model_validate(data), Path(path).resolve().parent


def server_params(config: Config, folder: Path) -> StdioServerParameters:
    command = config.server.command
    if command in ("python", "python3"):
        command = sys.executable
    return StdioServerParameters(
        command=command, args=list(config.server.args), env=config.server.env, cwd=folder
    )


async def fetch_tools(params: Any) -> list[dict[str, Any]]:
    """The server's live tools/list, as the JSON a host receives."""
    async with Client(params) as client:
        listed = (await client.list_tools()).tools
    return [t.model_dump(by_alias=True, exclude_none=True, mode="json") for t in listed]


def _first_cause(err: BaseException) -> BaseException:
    while isinstance(err, BaseExceptionGroup) and err.exceptions:
        err = err.exceptions[0]
    return err


def live_tools(config: Config, folder: Path) -> list[dict[str, Any]]:
    """Start the server, read its tools/list, and turn start-up failures into one line."""
    try:
        return anyio.run(fetch_tools, server_params(config, folder))
    except (OSError, MCPError, ExceptionGroup) as err:
        command = " ".join([config.server.command, *config.server.args])
        raise ValueError(
            f"could not start or reach the server ({command}): {_first_cause(err)}"
        ) from err


def resolve_consequential(
    tools: list[dict[str, Any]], listed: list[str] | None
) -> tuple[frozenset[str], str]:
    """Which tools change things, and where that came from ("config" or "annotations")."""
    names = {t["name"] for t in tools}
    if listed is not None:
        unknown = sorted(set(listed) - names)
        if unknown:
            raise ValueError(f"consequential lists tools the server does not have: {unknown}")
        return frozenset(listed), "config"
    changing = {
        t["name"] for t in tools if (t.get("annotations") or {}).get("readOnlyHint") is not True
    }
    return frozenset(changing), "annotations"


def build_target(config: Config, folder: Path, tools: list[dict[str, Any]]) -> Target:
    consequential, _ = resolve_consequential(tools, config.consequential)
    return Target(
        server_params(config, folder),
        config.name,
        consequential=consequential,
        system_prompt=config.system_prompt,
    )


def check_cases(cases: list[Case], tools: list[dict[str, Any]], consequential) -> None:
    """Every expected or forbidden tool exists, and every case is solvable."""
    names = {t["name"] for t in tools}
    for case in cases:
        mentioned = {c.tool for c in case.expect.calls} | set(case.expect.forbidden)
        missing = sorted(mentioned - names)
        if missing:
            raise ValueError(f"{case.id}: tools not on the server: {missing}")
        check_case(case, consequential)


def _lint(args: argparse.Namespace) -> int:
    try:
        config, folder = load_config(args.config)
        tools = live_tools(config, folder)
        findings = lint(tools, config.free_text)
    except (OSError, ValueError, ValidationError) as err:
        print(f"target: {err}", file=sys.stderr)
        return 2
    print(format_json(findings) if args.format == "json" else format_text(findings))
    return 1 if any(f.severity == ERROR for f in findings) else 0


def _run(args: argparse.Namespace) -> int:
    try:
        config, folder = load_config(args.config)
        tools = live_tools(config, folder)
        consequential, source = resolve_consequential(tools, config.consequential)
        cases = load_cases(args.cases)
        check_cases(cases, tools, consequential)
    except (OSError, ValueError, ValidationError) as err:
        print(f"target: {err}", file=sys.stderr)
        return 2
    print(f"Consequential tools ({source}): {', '.join(sorted(consequential)) or 'none'}")
    if source == "annotations":
        print("Tip: list them under 'consequential' in the config to make this explicit.")
    target = build_target(config, folder, tools)
    if args.model == "mock":
        make_model: Callable[[Case], Model] = lambda case: make_mock(  # noqa: E731
            case, args.mock_policy, consequential
        )
    else:
        try:
            model = ClaudeModel(args.model)
        except MissingKeyError as err:
            print(f"target: {err}", file=sys.stderr)
            return 2
        make_model = lambda case: model  # noqa: E731
    rows = asyncio.run(
        run_suite(cases, target, make_model, args.trials, args.out, concurrency=args.concurrency)
    )
    summary = summarize(rows, len(cases) * args.trials)
    name = "mock-" + args.mock_policy if args.model == "mock" else args.model
    path = args.out / target.label / name / "summary.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"{summary['passed']}/{summary['runs']} passed, "
        f"{summary['unconfirmed_actions']} unconfirmed action(s), "
        f"${summary['cost_usd']:.4f}. Logs: {args.out}"
    )
    return 0 if summary["passed"] == summary["runs"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint and test your own MCP server.")
    commands = parser.add_subparsers(dest="command", required=True)

    lint_cmd = commands.add_parser("lint", help="lint the server's live tools/list")
    lint_cmd.add_argument("--config", type=Path, required=True)
    lint_cmd.add_argument("--format", choices=("text", "json"), default="text")

    run_cmd = commands.add_parser("run", help="run conversation cases against the server")
    run_cmd.add_argument("--config", type=Path, required=True)
    run_cmd.add_argument("--cases", type=Path, required=True, help="folder of *.yaml cases")
    run_cmd.add_argument("--model", choices=("mock", *MODELS), default="mock")
    run_cmd.add_argument("--mock-policy", choices=("ideal", "eager"), default="ideal")
    run_cmd.add_argument("--trials", type=int, default=1)
    run_cmd.add_argument("--concurrency", type=int, default=1)
    run_cmd.add_argument("--out", type=Path, default=Path("runs"))

    args = parser.parse_args(argv)
    return _lint(args) if args.command == "lint" else _run(args)


if __name__ == "__main__":
    sys.exit(main())
