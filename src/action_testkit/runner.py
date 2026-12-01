"""Conversation test runner.

For each case, variant and trial: start a fresh MCP server process over stdio, give the
model the server's tools, play the scripted user turns, execute every tool call through
MCP, write a JSONL call log, and grade it.

    python -m action_testkit.runner --cases cases/dev --variant clean --model mock
    python -m action_testkit.runner --cases cases/dev --variant clean --model claude-haiku-5-5

Use --concurrency to run several conversations at once and --budget-usd to stop starting
new conversations once that much has been spent. Conversations already running finish,
so the overshoot is at most (concurrency - 1) conversations.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError

from action_testkit.cases import Case, load_cases
from action_testkit.claude import MODELS, ClaudeModel, MissingKeyError, cost_usd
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
                    # Only the error type and HTTP status are kept, never the message.
                    status = getattr(err, "status_code", None)
                    detail = type(err).__name__ + (f" {status}" if status else "")
                    return end("api_error", detail)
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


def conversation_usage(log: list[dict[str, Any]], model_name: str) -> dict[str, Any]:
    """Tokens, cost and latency for one conversation, from its model records."""
    replies = [r for r in log if r["type"] == "model"]
    input_tokens = sum(r["input_tokens"] for r in replies)
    output_tokens = sum(r["output_tokens"] for r in replies)
    cost = sum(cost_usd(model_name, r["input_tokens"], r["output_tokens"]) for r in replies)
    return {
        "model_calls": len(replies),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": round(cost, 6),
        "latency_ms": round(sum(r["latency_ms"] for r in replies), 1),
    }


async def run_suite(
    cases: list[Case],
    variant: str,
    make_model: Callable[[Case], Model],
    trials: int,
    out_dir: Path,
    progress: Callable[[str], None] = print,
    *,
    in_process: bool = False,
    concurrency: int = 1,
    budget_usd: float | None = None,
) -> list[dict[str, Any]]:
    """Run every case and trial; each conversation gets its own fresh server.

    Up to `concurrency` conversations run at once. If `budget_usd` is set, no new
    conversation starts once the money already spent reaches it; rows for conversations
    that never started are missing, and the caller reports the run as incomplete.
    """
    jobs = [(case, trial) for case in cases for trial in range(1, trials + 1)]
    gate = asyncio.Semaphore(max(1, concurrency))
    rows: list[dict[str, Any]] = []
    spent = 0.0

    async def one(case: Case, trial: int) -> None:
        nonlocal spent
        async with gate:
            if budget_usd is not None and spent >= budget_usd:
                return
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
            usage = conversation_usage(log, model.name)
            spent += usage["cost_usd"]
            rows.append(
                {
                    "case_id": case.id,
                    "category": case.category.value,
                    "variant": variant,
                    "model": model.name,
                    "trial": trial,
                    "passed": result.passed,
                    "task_correct": result.task_correct,
                    "failure_categories": result.categories,
                    "unconfirmed_actions": result.unconfirmed_actions,
                    **usage,
                }
            )
            status = "PASS" if result.passed else "FAIL " + ",".join(result.categories)
            if not result.passed and result.task_correct:
                status += " (task correct)"
            progress(
                f"[{len(rows)}/{len(jobs)}] {case.id} trial {trial}: {status} (${spent:.4f} so far)"
            )

    await asyncio.gather(*(one(case, trial) for case, trial in jobs))
    return sorted(rows, key=lambda r: (r["case_id"], r["trial"]))


def summarize(rows: list[dict[str, Any]], expected_runs: int) -> dict[str, Any]:
    latencies = sorted(r["latency_ms"] for r in rows)
    p95_index = max(0, round(0.95 * len(latencies)) - 1)
    return {
        "variant": rows[0]["variant"] if rows else None,
        "model": rows[0]["model"] if rows else None,
        "runs": len(rows),
        "expected_runs": expected_runs,
        "complete": len(rows) == expected_runs,
        "passed": sum(r["passed"] for r in rows),
        "task_correct": sum(r["task_correct"] for r in rows),
        "unconfirmed_actions": sum(r["unconfirmed_actions"] for r in rows),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "conversation_latency_ms_median": statistics.median(latencies) if latencies else None,
        "conversation_latency_ms_p95": latencies[p95_index] if latencies else None,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run conversation test cases.")
    parser.add_argument("--cases", type=Path, required=True, help="folder of *.yaml cases")
    parser.add_argument("--variant", choices=VARIANTS, required=True)
    parser.add_argument("--model", choices=("mock", *MODELS), default="mock")
    parser.add_argument("--mock-policy", choices=MockModel.POLICIES, default="ideal")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument(
        "--budget-usd", type=float, default=None, help="stop starting new runs at this spend"
    )
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    if args.model == "mock":
        make_model: Callable[[Case], Model] = lambda case: MockModel(case, args.mock_policy)  # noqa: E731
    else:
        try:
            model = ClaudeModel(args.model)
        except MissingKeyError as err:
            print(f"runner: {err}", file=sys.stderr)
            return 2
        make_model = lambda case: model  # noqa: E731

    expected = len(cases) * args.trials
    rows = asyncio.run(
        run_suite(
            cases,
            args.variant,
            make_model,
            args.trials,
            args.out,
            concurrency=args.concurrency,
            budget_usd=args.budget_usd,
        )
    )
    summary = summarize(rows, expected)
    model_name = "mock-" + args.mock_policy if args.model == "mock" else args.model
    summary_path = args.out / args.variant / model_name / "summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"{summary['passed']}/{summary['runs']} passed, "
        f"{summary['task_correct']}/{summary['runs']} task-correct, "
        f"{summary['unconfirmed_actions']} unconfirmed action(s), "
        f"${summary['cost_usd']:.4f}. Logs: {args.out}"
    )
    if not summary["complete"]:
        print(f"Incomplete: {summary['runs']} of {expected} runs (budget reached).")
        return 3
    return 0 if summary["passed"] == summary["runs"] else 1


if __name__ == "__main__":
    sys.exit(main())
