"""Test-case format: strict validation, and the dev cases load and make sense."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from action_testkit.cases import Case, load_cases
from action_testkit.service.server import load_variant

DEV = Path(__file__).resolve().parents[1] / "cases" / "dev"

VALID = {
    "id": "dev-999",
    "category": "happy_path",
    "goal": "Book a table.",
    "turns": [{"user": "Book it."}, {"user": "Yes.", "confirms": True}],
    "expect": {"calls": [{"tool": "book_table", "args": {"party_size": 2}}]},
}


def with_change(**changes) -> dict:
    return {**VALID, **changes}


def test_valid_case_loads():
    assert Case.model_validate(VALID).id == "dev-999"


@pytest.mark.parametrize(
    "bad",
    [
        with_change(unexpected_key=1),
        with_change(category="not_a_category"),
        with_change(id="Dev 1"),
        with_change(turns=[]),
        with_change(turns=[{"user": "Book it.", "confirm": True}]),
        with_change(expect={"calls": [], "forbiden": ["book_table"]}),
    ],
)
def test_strict_validation_rejects(bad):
    with pytest.raises(ValidationError):
        Case.model_validate(bad)


def test_consequential_call_needs_a_confirming_turn():
    with pytest.raises(ValidationError, match="confirming turn"):
        Case.model_validate(with_change(turns=[{"user": "Book it."}]))


def test_tool_cannot_be_both_expected_and_forbidden():
    bad = with_change(expect={"calls": [{"tool": "book_table"}], "forbidden": ["book_table"]})
    with pytest.raises(ValidationError, match="both expected and forbidden"):
        Case.model_validate(bad)


def test_yaml_booleans_stay_strict(tmp_path):
    # YAML reads unquoted `no` as false; a string where a boolean is expected must fail.
    text = yaml.safe_dump(with_change(turns=[{"user": "Yes.", "confirms": "maybe"}]))
    path = tmp_path / "bad.yaml"
    path.write_text(text)
    with pytest.raises(ValidationError):
        load_cases(tmp_path)


def test_duplicate_ids_are_rejected(tmp_path):
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / name).write_text(yaml.safe_dump(VALID))
    with pytest.raises(ValueError, match="Duplicate"):
        load_cases(tmp_path)


def test_dev_cases_load_and_cover_every_category():
    cases = load_cases(DEV)
    assert len(cases) == 12
    assert {c.category.value for c in cases} == {
        "happy_path",
        "missing_info",
        "confirm",
        "cancel",
        "service_error",
        "ambiguous",
    }


def test_dev_cases_only_reference_real_tools_and_parameters():
    tools = {t["name"]: set(t["inputSchema"]["properties"]) for t in load_variant("clean")}
    params = set().union(*tools.values())
    for case in load_cases(DEV):
        for call in case.expect.calls:
            assert call.tool in tools, (case.id, call.tool)
            assert set(call.args) <= tools[call.tool], (case.id, call.args)
        assert set(case.expect.forbidden) <= set(tools), case.id
        for turn in case.turns:
            assert set(turn.supplies) <= params, (case.id, turn.supplies)
