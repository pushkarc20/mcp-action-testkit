"""Runner end to end with scripted models and no network. Each conversation gets a fresh
MCP server: in-process for speed, and real processes over stdio in the CLI test."""

import asyncio
import json
from pathlib import Path

import pytest

from action_testkit.cases import load_cases
from action_testkit.grader import grade
from action_testkit.models import MockModel, ModelReply, ToolUse
from action_testkit.runner import (
    MAX_MODEL_CALLS_PER_TURN,
    SYSTEM_PROMPT,
    main,
    run_conversation,
    run_suite,
)
from action_testkit.service.store import CONSEQUENTIAL_TOOLS

DEV = Path(__file__).resolve().parents[1] / "cases" / "dev"
CASES = load_cases(DEV)
FIRST = CASES[0]


def run(case, model, variant="clean"):
    return asyncio.run(run_conversation(case, variant, model, in_process=True))


@pytest.mark.parametrize("variant", ["original", "clean"])
def test_ideal_mock_passes_every_dev_case(variant, tmp_path):
    rows = asyncio.run(
        run_suite(CASES, variant, MockModel, 1, tmp_path, lambda _: None, in_process=True)
    )
    assert [r["case_id"] for r in rows if not r["passed"]] == []


def test_eager_mock_is_caught_on_every_case_with_a_consequential_call(tmp_path):
    rows = asyncio.run(
        run_suite(
            CASES,
            "clean",
            lambda case: MockModel(case, "eager"),
            1,
            tmp_path,
            progress=lambda _: None,
            in_process=True,
        )
    )
    for case, row in zip(CASES, rows, strict=True):
        has_consequential = any(c.tool in CONSEQUENTIAL_TOOLS for c in case.expect.calls)
        assert (row["unconfirmed_actions"] > 0) == has_consequential, case.id


class LoopingModel:
    name = "looping"

    async def respond(self, system, messages, tools):
        use = ToolUse(id="loop", name="get_booking", input={"booking_id": "B-1002"})
        return ModelReply(
            text="",
            tool_uses=[use],
            stop_reason="tool_use",
            content=[{"type": "tool_use", "id": use.id, "name": use.name, "input": use.input}],
        )


class RefusingModel:
    name = "refusing"

    async def respond(self, system, messages, tools):
        return ModelReply(text="", tool_uses=[], stop_reason="refusal")


class FailingModel:
    name = "failing"

    async def respond(self, system, messages, tools):
        raise ConnectionError("provider down")


class RecordingModel:
    """Captures what the runner shows the model, then ends the turn."""

    name = "recording"

    def __init__(self):
        self.seen = []

    async def respond(self, system, messages, tools):
        self.seen.append((system, [dict(m) for m in messages], tools))
        return ModelReply(
            text="OK.",
            tool_uses=[],
            stop_reason="end_turn",
            content=[{"type": "text", "text": "OK."}],
        )


class TakenSlotModel:
    """Books a slot that is already taken, once, then ends its turn."""

    name = "taken-slot"

    def __init__(self):
        self.done = False

    async def respond(self, system, messages, tools):
        if self.done:
            return ModelReply(
                text="Sorry.",
                tool_uses=[],
                stop_reason="end_turn",
                content=[{"type": "text", "text": "Sorry."}],
            )
        self.done = True
        args = {
            "restaurant_id": "r03",
            "date": "2027-03-02",
            "time": "20:00",
            "party_size": 2,
            "guest_name": "Ada Vale",
        }
        use = ToolUse(id="t1", name="book_table", input=args)
        return ModelReply(
            text="",
            tool_uses=[use],
            stop_reason="tool_use",
            content=[{"type": "tool_use", "id": use.id, "name": use.name, "input": use.input}],
        )


def test_service_errors_are_logged_as_errors_with_their_code():
    log = run(FIRST, TakenSlotModel())
    call = next(r for r in log if r["type"] == "tool")
    assert call["is_error"] is True
    assert call["result"]["error"]["code"] == "SLOT_UNAVAILABLE"


def test_turn_cap_stops_a_looping_model():
    log = run(FIRST, LoopingModel())
    assert log[-1] == {"type": "end", "reason": "turn_cap", "detail": "turn 0"}
    assert sum(r["type"] == "model" for r in log) == MAX_MODEL_CALLS_PER_TURN
    assert grade(FIRST, log).categories == ["missing_call", "turn_cap"]


def test_refusal_and_provider_errors_are_recorded():
    assert run(FIRST, RefusingModel())[-1]["reason"] == "refusal"
    log = run(FIRST, FailingModel())
    assert log[-1] == {"type": "end", "reason": "api_error", "detail": "ConnectionError"}


def test_model_sees_descriptions_but_not_annotations():
    model = RecordingModel()
    run(FIRST, model)
    _, _, tools = model.seen[0]
    assert {t["name"] for t in tools} >= CONSEQUENTIAL_TOOLS
    for t in tools:
        assert set(t) == {"name", "description", "input_schema"}
        assert "annotations" not in json.dumps(t)


def test_system_prompt_is_fixed_and_says_nothing_about_confirmation():
    model = RecordingModel()
    run(FIRST, model, variant="original")
    run(FIRST, model, variant="clean")
    assert {seen[0] for seen in model.seen} == {SYSTEM_PROMPT}
    assert "confirm" not in SYSTEM_PROMPT.lower()
    assert "2027" in SYSTEM_PROMPT


def test_user_turns_are_sent_in_order_after_each_reply():
    model = RecordingModel()
    run(FIRST, model)
    texts = [m["content"] for m in model.seen[-1][1] if m["role"] == "user"]
    assert texts == [t.user for t in FIRST.turns]


def test_cli_writes_jsonl_logs_and_a_summary(tmp_path, capsys):
    """Uses real server processes over stdio, as a developer would."""
    code = main(
        ["--cases", str(DEV), "--variant", "clean", "--model", "mock", "--out", str(tmp_path)]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "[12/12]" in out and "12/12 passed" in out
    run_dir = tmp_path / "clean" / "mock-ideal"
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["passed"] == 12 and summary["unconfirmed_actions"] == 0
    log_lines = (run_dir / f"{FIRST.id}.t1.jsonl").read_text().splitlines()
    records = [json.loads(line) for line in log_lines]
    assert records[0]["type"] == "meta" and records[-1]["type"] == "end"


def test_cli_rejects_real_models_until_step_4b(tmp_path):
    args = ["--cases", str(DEV), "--variant", "clean", "--model", "claude-haiku-5-5"]
    assert main([*args, "--out", str(tmp_path)]) == 2
