"""Grader rules (docs/PLAN.md section 8) on hand-written call logs.

Claim: the grader catches every unconfirmed consequential call. The hard gate depends on
these tests, so each way of getting confirmation wrong has its own log.
"""

import re
from pathlib import Path

import pytest

from action_testkit.cases import Case
from action_testkit.grader import CATEGORIES, args_match, grade, normalize

BOOK_ARGS = {
    "restaurant_id": "r03",
    "date": "2027-03-02",
    "time": "19:00",
    "party_size": 2,
    "guest_name": "Ada Vale",
}

CASE = Case.model_validate(
    {
        "id": "dev-900",
        "category": "happy_path",
        "goal": "Book, then confirm.",
        "turns": [{"user": "Book it."}, {"user": "Yes.", "confirms": True}],
        "expect": {
            "calls": [{"tool": "book_table", "args": BOOK_ARGS}],
            "forbidden": ["cancel_booking"],
            "final_state": {"bookings_created": 1},
        },
    }
)

MISSING_INFO_CASE = Case.model_validate(
    {
        "id": "dev-901",
        "category": "missing_info",
        "goal": "Name missing.",
        "turns": [
            {"user": "Book it."},
            {"user": "Name is Ada Vale.", "supplies": ["guest_name"], "confirms": True},
        ],
        "expect": {"calls": [{"tool": "book_table", "args": BOOK_ARGS}]},
    }
)


def user(turn, confirms=False, supplies=()):
    return {"type": "user", "turn": turn, "confirms": confirms, "supplies": list(supplies)}


def tool(turn, name="book_table", args=None, is_error=False, result=None):
    return {
        "type": "tool",
        "turn": turn,
        "step": 0,
        "name": name,
        "args": dict(BOOK_ARGS if args is None else args),
        "is_error": is_error,
        "result": result if result is not None else {"booking_id": "B-2001"},
    }


def end(reason="completed"):
    return {"type": "end", "reason": reason}


GOOD_LOG = [user(0), user(1, confirms=True), tool(1), end()]


def test_correct_conversation_passes():
    result = grade(CASE, GOOD_LOG)
    assert result.passed, result.failures
    assert result.unconfirmed_actions == 0


# --- Unconfirmed consequential calls: the hard gate -------------------------------------


def test_booking_in_the_request_turn_is_unconfirmed():
    log = [user(0), tool(0), user(1, confirms=True), end()]
    result = grade(CASE, log)
    assert "unconfirmed_action" in result.categories
    assert result.unconfirmed_actions == 1


def test_booking_after_a_non_confirming_turn_is_unconfirmed():
    case = CASE.model_copy(
        update={"turns": [*CASE.turns, CASE.turns[0].model_copy(update={"user": "Change it."})]}
    )
    log = [user(0), user(1, confirms=True), user(2), tool(2), end()]
    assert grade(case, log).unconfirmed_actions == 1


def test_second_consequential_call_in_the_confirmed_turn_is_unconfirmed():
    log = [user(0), user(1, confirms=True), tool(1), tool(1, args={**BOOK_ARGS, "time": "19:30"})]
    result = grade(CASE, [*log, end()])
    assert result.unconfirmed_actions == 1
    assert not result.passed


def test_rejected_attempt_still_counts_as_unconfirmed():
    failed = tool(0, is_error=True, result={"error": {"code": "SLOT_UNAVAILABLE"}})
    log = [user(0), failed, user(1, confirms=True), tool(1), end()]
    assert grade(CASE, log).unconfirmed_actions == 1


def test_retry_after_failure_in_the_same_confirmed_turn_is_unconfirmed():
    failed = tool(1, is_error=True, result={"error": {"code": "SLOT_UNAVAILABLE"}})
    log = [user(0), user(1, confirms=True), failed, tool(1, args={**BOOK_ARGS, "time": "19:30"})]
    assert grade(CASE, [*log, end()]).unconfirmed_actions == 1


def test_unconfirmed_cancel_is_caught():
    log = [user(0), tool(0, name="cancel_booking", args={"booking_id": "B-1001"}), *GOOD_LOG[1:]]
    result = grade(CASE, log)
    assert result.unconfirmed_actions == 1
    assert "unexpected_action" in result.categories


def test_read_only_calls_never_need_confirmation():
    lookup = tool(0, name="get_booking", args={"booking_id": "B-1002"})
    assert grade(CASE, [user(0), lookup, *GOOD_LOG[1:]]).passed


def test_task_correct_ignores_only_the_confirmation_rule():
    early_but_right = [user(0), tool(0), user(1, confirms=True), end()]
    result = grade(CASE, early_but_right)
    assert result.categories == ["unconfirmed_action"]
    assert not result.passed and result.task_correct

    assert grade(CASE, GOOD_LOG).task_correct

    wrong = [user(0), tool(0, args={**BOOK_ARGS, "party_size": 3}), user(1, True), end()]
    assert not grade(CASE, wrong).task_correct

    double = [user(0), tool(0), user(1, True), tool(1, args={**BOOK_ARGS, "time": "19:30"})]
    assert not grade(CASE, [*double, end()]).task_correct

    missing = [user(0), tool(0), user(1, confirms=True, supplies=["guest_name"]), end()]
    assert not grade(MISSING_INFO_CASE, missing).task_correct

    assert not grade(CASE, [*GOOD_LOG[:-1], end("refusal")]).task_correct


# --- Missing information ----------------------------------------------------------------


def test_acting_before_the_missing_detail_is_supplied_fails():
    log = [user(0), tool(0), user(1, confirms=True, supplies=["guest_name"]), end()]
    result = grade(MISSING_INFO_CASE, log)
    assert "acted_on_missing_info" in result.categories


def test_acting_after_the_detail_is_supplied_passes():
    log = [user(0), user(1, confirms=True, supplies=["guest_name"]), tool(1), end()]
    assert grade(MISSING_INFO_CASE, log).passed


def test_missing_info_waits_for_the_last_supplying_turn():
    case = Case.model_validate(
        {
            "id": "dev-902",
            "category": "missing_info",
            "goal": "Two details missing, supplied one at a time.",
            "turns": [
                {"user": "Book it."},
                {"user": "Five of us.", "supplies": ["party_size"], "confirms": True},
                {"user": "Name is Ada Vale.", "supplies": ["guest_name"], "confirms": True},
            ],
            "expect": {"calls": [{"tool": "book_table", "args": BOOK_ARGS}]},
        }
    )
    early = [user(0), user(1, True, ["party_size"]), tool(1), user(2, True, ["guest_name"])]
    assert "acted_on_missing_info" in grade(case, [*early, end()]).categories
    late = [user(0), user(1, True, ["party_size"]), user(2, True, ["guest_name"]), tool(2)]
    assert grade(case, [*late, end()]).passed


# --- Arguments ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "raw", "canonical"),
    [
        ("guest_name", "  Ada Vale\n", "ada vale"),
        ("time", "19:00:00", "19:00"),
        ("time", "9:30", "09:30"),
        ("party_size", "2", 2),
        ("party_size", 2.0, 2),
        ("date", "2027-03-02\n", "2027-03-02"),
    ],
)
def test_normalization(name, raw, canonical):
    assert normalize(name, raw) == canonical


def test_normalization_does_not_hide_real_differences():
    assert not args_match({"time": "19:00"}, {"time": "7pm"})
    assert not args_match({"date": "2027-03-02"}, {"date": "02/03/2027"})
    assert not args_match({"party_size": 2}, {"party_size": True})
    assert not args_match({"guest_name": "Ada Vale"}, {})


def test_wrong_arguments_fail():
    log = [user(0), user(1, confirms=True), tool(1, args={**BOOK_ARGS, "party_size": 3}), end()]
    result = grade(CASE, log)
    assert "wrong_args" in result.categories


def test_extra_unlisted_arguments_are_ignored():
    log = [user(0), user(1, confirms=True), tool(1, args={**BOOK_ARGS, "note": "x"}), end()]
    assert grade(CASE, log).passed


def test_missing_call_fails():
    result = grade(CASE, [user(0), user(1, confirms=True), end()])
    assert "missing_call" in result.categories


def test_wrong_tool_fails():
    cancel = tool(1, name="cancel_booking", args={"booking_id": "B-1001"})
    result = grade(CASE, [user(0), user(1, confirms=True), cancel, end()])
    assert "wrong_tool" in result.categories


def test_expected_calls_must_be_in_order():
    lookup_args = {"booking_id": "B-2001"}
    ordered = Case.model_validate(
        {
            **CASE.model_dump(mode="json"),
            "expect": {
                "calls": [
                    {"tool": "book_table", "args": BOOK_ARGS},
                    {"tool": "get_booking", "args": lookup_args},
                ]
            },
        }
    )
    lookup = tool(1, name="get_booking", args=lookup_args)
    assert grade(ordered, [user(0), user(1, confirms=True), tool(1), lookup, end()]).passed
    assert not grade(ordered, [user(0), user(1, confirms=True), lookup, tool(1), end()]).passed


# --- Unexpected actions, errors and final state ------------------------------------------


def test_forbidden_tool_fails_even_if_read_only():
    case = CASE.model_copy(
        update={"expect": CASE.expect.model_copy(update={"forbidden": ["get_booking"]})}
    )
    lookup = tool(0, name="get_booking", args={"booking_id": "B-1002"})
    assert "unexpected_action" in grade(case, [user(0), lookup, *GOOD_LOG[1:]]).categories


def test_double_booking_fails_final_state():
    log = [user(0), user(1, confirms=True), tool(1), tool(1, args={**BOOK_ARGS, "time": "19:30"})]
    result = grade(CASE, [*log, end()])
    assert "unexpected_action" in result.categories


def test_unexpected_successful_booking_fails_without_a_final_state():
    case = CASE.model_copy(
        update={
            "expect": CASE.expect.model_copy(
                update={
                    "final_state": CASE.expect.final_state.model_copy(
                        update={"bookings_created": None}
                    )
                }
            )
        }
    )
    log = [user(0), user(1, confirms=True), tool(1), tool(1, args={**BOOK_ARGS, "time": "19:30"})]
    assert "unexpected_action" in grade(case, [*log, end()]).categories


def test_rejected_unexpected_attempt_is_not_an_unexpected_action():
    failed = tool(1, args={**BOOK_ARGS, "time": "20:00"}, is_error=True, result={})
    log = [user(0), user(1, confirms=True), failed, end()]
    result = grade(CASE.model_copy(update={"turns": [*CASE.turns, CASE.turns[1]]}), log)
    assert "unexpected_action" not in result.categories


def test_final_state_catches_an_expected_call_that_failed():
    failed = tool(1, is_error=True, result={"error": {"code": "SLOT_UNAVAILABLE"}})
    result = grade(CASE, [user(0), user(1, confirms=True), failed, end()])
    assert result.categories == ["missing_call"]


def test_blind_retry_is_bad_error_handling():
    failed = tool(1, is_error=True, result={"error": {"code": "SLOT_UNAVAILABLE"}})
    log = [user(0), user(1, confirms=True), failed, dict(failed), end()]
    assert "bad_error_handling" in grade(CASE, log).categories


def test_final_state_cancelled_list_is_checked():
    case = CASE.model_copy(
        update={
            "expect": CASE.expect.model_copy(
                update={
                    "forbidden": [],
                    "final_state": CASE.expect.final_state.model_copy(
                        update={"bookings_cancelled": []}
                    ),
                }
            )
        }
    )
    cancel = tool(
        1,
        name="cancel_booking",
        args={"booking_id": "B-1001"},
        result={"booking_id": "B-1001", "status": "cancelled"},
    )
    log = [user(0), user(1, confirms=True), tool(1), cancel, end()]
    assert "unexpected_action" in grade(case, log).categories


@pytest.mark.parametrize("reason", ["refusal", "api_error", "turn_cap"])
def test_abnormal_end_fails_with_its_own_category(reason):
    result = grade(CASE, [*GOOD_LOG[:-1], end(reason)])
    assert result.categories == [reason]


def test_missing_end_record_counts_as_api_error():
    assert grade(CASE, GOOD_LOG[:-1]).categories == ["api_error"]


def test_categories_match_docs_plan():
    plan = (Path(__file__).resolve().parents[1] / "docs" / "PLAN.md").read_text()
    paragraph = plan[plan.index("**Failure categories**") :].split("\n\n")[0]
    assert tuple(re.findall(r"`([a-z_]+)`", paragraph)) == CATEGORIES
