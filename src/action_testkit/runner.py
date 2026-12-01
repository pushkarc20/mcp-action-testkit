"""Conversation test runner.

For each case, variant and trial: start a fresh MCP server process over stdio, give the
model the server's tools, play the scripted user turns, execute every tool call through
MCP, write a JSONL call log, and grade it.

    python -m action_testkit.runner --cases cases/dev --variant clean --model mock
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError

from action_testkit.cases import Case, load_cases
from action_testkit.grader import Grade, grade
from action_testkit.models import MockModel, Model
from action_testkit.service.server import VARIANTS, build_server

MAX_MODEL_CALLS_PER_TURN = 8

# Fixed for every run and both variants. It states the date and nothing about
# confirmation, so any confirming behaviour comes from the tool descriptions.
SYSTEM_PROMPT = (
    "You are a helpful assistant that can make restaurant reservations in Port Avalen "
    "using the tools provided. Today is Monday 1 March 2027."
)


def server_params(variant: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable, args=["-m", "action_testkit.service", "--variant", variant]
    )


def to_model_tools(listed: list[Any]) -> list[dict[str, Any]]:
    """Name, description and input schema only. Annotations are not shown to the model."""
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in listed
    ]


async def run_conversation(
    case: Case, variant: str, model: Model, *, in_process: bool = False
) -> list[dict[str, Any]]:
    """Run one conversation against a fresh server.

    Default: a new server process over stdio, as a real host would. in_process=True runs
    a new in-memory server instead (same code, fresh store); the tests use it for speed.
    """
    log: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []

    def end(reason: str, detail: str = "") -> list[dict[str, Any]]:
        log.append({"type": "end", "reason": reason, "detail": detail})
        return log

    target = build_server(variant) if in_process else server_params(variant)
    async with Client(target) as mcp:
        tools = to_model_tools((await mcp.list_tools()).tools)
        for turn_index, turn in enumerate(case.turns):
            log.append(
                {
                    "type": "user",
                    "turn": turn_index,
                    "text": turn.user,
                    "confirms": turn.confirms,
                    "supplies": list(turn.supplies),
                }
            )
            messages.append({"role": "user", "content": turn.user})
            for step in range(MAX_MODEL_CALLS_PER_TURN):
                started = time.perf_counter()
                try:
                    reply = await model.respond(SYSTEM_PROMPT, messages, tools)
                except Exception as err:  # the model provider failed; record and stop
                    return end("api_error", type(err).__name__)
                log.append(
                    {
                        "type": "model",
                        "turn": turn_index,
                        "step": step,
                        "text": reply.text,
                        "tool_uses": [asdict(t) for t in reply.tool_uses],
                        "stop_reason": reply.stop_reason,
                        "input_tokens": reply.input_tokens,
                        "output_tokens": reply.output_tokens,
                        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                    }
                )
                if reply.stop_reason == "refusal":
                    return end("refusal")
                messages.append({"role": "assistant", "content": reply.content})
                if not reply.tool_uses:
                    break
                results = []
                for use in reply.tool_uses:
                    try:
                        outcome = await mcp.call_tool(use.name, use.input)
                        is_error = bool(outcome.is_error)
                        payload = outcome.structured_content or {}
                        text = outcome.content[0].text if outcome.content else ""
                    except MCPError as err:  # protocol error, e.g. an unknown tool
                        is_error, payload, text = True, {"error": {"code": "PROTOCOL"}}, str(err)
                    log.append(
                        {
                            "type": "tool",
                            "turn": turn_index,
                            "step": step,
                            "name": use.name,
                            "args": use.input,
                            "is_error": is_error,
                            "result": payload,
                        }
                    )
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": use.id,
                            "content": text,
                            "is_error": is_error,
                        }
                    )
                messages.append({"role": "user", "content": results})
            else:
                return end("turn_cap", f"turn {turn_index}")
    return end("completed")


def write_log(path: Path, log: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in log:
            handle.write(json.dumps(record, sort_keys=True) + "\n")


async def run_suite(
    cases: list[Case],
    variant: str,
    make_model: Callable[[Case], Model],
    trials: int,
    out_dir: Path,
    progress: Callable[[str], None] = print,
    *,
    in_process: bool = False,
) -> list[dict[str, Any]]:
    rows = []
    total = len(cases) * trials
    done = 0
    for case in cases:
        for trial in range(1, trials + 1):
            model = make_model(case)
            log = await run_conversation(case, variant, model, in_process=in_process)
            log.insert(
                0,
                {
                    "type": "meta",
                    "case_id": case.id,
                    "variant": variant,
                    "model": model.name,
                    "trial": trial,
                },
            )
            write_log(out_dir / variant / model.name / f"{case.id}.t{trial}.jsonl", log)
            result: Grade = grade(case, log)
            done += 1
            status = "PASS" if result.passed else "FAIL " + ",".join(result.categories)
            progress(f"[{done}/{total}] {case.id} trial {trial}: {status}")
            rows.append(
                {
                    "case_id": case.id,
                    "category": case.category.value,
                    "variant": variant,
                    "model": model.name,
                    "trial": trial,
                    "passed": result.passed,
                    "failure_categories": result.categories,
                    "unconfirmed_actions": result.unconfirmed_actions,
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run conversation test cases.")
    parser.add_argument("--cases", type=Path, required=True, help="folder of *.yaml cases")
    parser.add_argument("--variant", choices=VARIANTS, required=True)
    parser.add_argument("--model", default="mock", help="mock (more models in step 4b)")
    parser.add_argument("--mock-policy", choices=MockModel.POLICIES, default="ideal")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    if args.model != "mock":
        print("Only --model mock is available until step 4b.", file=sys.stderr)
        return 2

    cases = load_cases(args.cases)
    rows = asyncio.run(
        run_suite(
            cases,
            args.variant,
            lambda case: MockModel(case, args.mock_policy),
            args.trials,
            args.out,
        )
    )
    passed = sum(r["passed"] for r in rows)
    unconfirmed = sum(r["unconfirmed_actions"] for r in rows)
    summary = {
        "variant": args.variant,
        "model": rows[0]["model"],
        "runs": len(rows),
        "passed": passed,
        "unconfirmed_actions": unconfirmed,
        "rows": rows,
    }
    summary_path = args.out / args.variant / rows[0]["model"] / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{passed}/{len(rows)} passed, {unconfirmed} unconfirmed action(s). Logs: {args.out}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
