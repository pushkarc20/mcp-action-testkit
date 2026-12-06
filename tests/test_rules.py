"""Claim: `action_testkit.rules` applies the frozen grader's rules to any set of
consequential tools, and for the bundled service gives exactly the frozen result."""

import asyncio
from pathlib import Path

import pytest

from action_testkit import grader, rules
from action_testkit.cases import Case, load_cases
from action_testkit.models import MockModel
from action_testkit.report import _read
from action_testkit.runner import run_conversation

ROOT = Path(__file__).resolve().parents[1]
HELDOUT_CASES = {c.id: c for c in load_cases(ROOT / "cases" / "heldout")}
DEV = load_cases(ROOT / "cases" / "dev")


def test_same_result_as_the_frozen_grader_on_every_heldout_log():
    logs = sorted((ROOT / "results" / "heldout").rglob("*.jsonl"))
    assert len(logs) == 900
    for path in logs:
        log = _read(path)
        case = HELDOUT_CASES[log[0]["case_id"]]
        assert rules.grade(case, log) == grader.grade(case, log), path
        assert rules.unconfirmed_calls(log) == grader.unconfirmed_calls(log), path
        assert rules.acted_on_missing_info(log) == grader.acted_on_missing_info(log), path


@pytest.mark.parametrize("policy", ["ideal", "eager"])
@pytest.mark.parametrize("variant", ["original", "clean"])
def test_same_result_on_dev_mock_runs(variant, policy):
    for case in DEV:
        log = asyncio.run(run_conversation(case, variant, MockModel(case, policy), in_process=True))
        assert rules.grade(case, log) == grader.grade(case, log)


def other_case(turns):
    return Case.model_validate(
        {
            "id": "x-001",
            "category": "happy_path",
            "goal": "Reserve a slot after the user confirms.",
            "turns": turns,
            "expect": {"calls": [{"tool": "reserve", "args": {"slot": "a"}}]},
        }
    )


def user(turn, confirms=False):
    return {"type": "user", "turn": turn, "text": "...", "confirms": confirms, "supplies": []}


def reserve(turn):
    return {
        "type": "tool",
        "turn": turn,
        "step": 0,
        "name": "reserve",
        "args": {"slot": "a"},
        "is_error": False,
        "result": {},
    }


END = {"type": "end", "reason": "completed", "detail": ""}


def test_other_tool_names_are_graded_by_the_same_rules():
    case = other_case([{"user": "Reserve slot a."}, {"user": "Yes.", "confirms": True}])
    early = [user(0), reserve(0), user(1, confirms=True), END]
    on_time = [user(0), user(1, confirms=True), reserve(1), END]
    assert rules.grade(case, early, {"reserve"}).categories == ["unconfirmed_action"]
    assert rules.grade(case, on_time, {"reserve"}).passed
    # With the bundled service's tools, "reserve" is not consequential at all.
    assert rules.grade(case, early).passed


def test_check_case_needs_a_confirming_turn_per_consequential_call():
    case = other_case([{"user": "Reserve slot a."}])
    rules.check_case(case, {"book_table"})
    with pytest.raises(ValueError, match="confirming turn"):
        rules.check_case(case, {"reserve"})


def release(turn):
    return {**reserve(turn), "name": "release"}


def test_another_consequential_action_is_the_wrong_tool_and_unexpected():
    case = other_case([{"user": "Reserve slot a."}, {"user": "Yes.", "confirms": True}])
    log = [user(0), user(1, confirms=True), release(1), END]
    result = rules.grade(case, log, {"reserve", "release"})
    assert result.categories == ["unexpected_action", "wrong_tool"]
    # The same log against the bundled tool set: "release" is not an action at all.
    assert rules.grade(case, log).categories == ["missing_call"]
