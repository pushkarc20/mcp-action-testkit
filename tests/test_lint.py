"""Schema linter: every rule fires on a bad example, stays quiet on a good one, and
matches the rule table committed in docs/PLAN.md."""

import copy
import json
import re
from pathlib import Path

import pytest

from action_testkit.lint import ERROR, RULES, LintInputError, lint, main
from action_testkit.service.server import load_variant

PLAN = Path(__file__).resolve().parents[1] / "docs" / "PLAN.md"

# The service's one genuinely free-text parameter. Recorded again in docs/PREREG.md.
SERVICE_FREE_TEXT = ("guest_name",)

# A tool that passes every rule. Each case below breaks exactly one thing.
GOOD_WRITE_TOOL = {
    "name": "book_table",
    "description": "Create a booking. Get explicit user confirmation first. Errors: SLOT_TAKEN.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "restaurant_id": {"type": "string", "description": "Id.", "pattern": "^r[0-9]{2}$"},
            "date": {"type": "string", "description": "Visit date.", "format": "date"},
            "party_size": {"type": "integer", "description": "People.", "minimum": 1},
        },
        "required": ["restaurant_id", "date", "party_size"],
    },
    "annotations": {"readOnlyHint": False},
}

GOOD_READ_TOOL = {
    "name": "get_booking",
    "description": "Look up a booking by its reference.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "booking_id": {"type": "string", "description": "Reference.", "pattern": "^B-.*$"}
        },
    },
    "annotations": {"readOnlyHint": True},
}


def broken(tool: dict, change) -> dict:
    tool = copy.deepcopy(tool)
    change(tool)
    return tool


def props(tool: dict) -> dict:
    return tool["inputSchema"]["properties"]


CASES = {
    "L001": broken(GOOD_WRITE_TOOL, lambda t: t.update(description="Confirm; errors.")),
    "L002": broken(GOOD_WRITE_TOOL, lambda t: props(t)["party_size"].pop("description")),
    "L003": broken(GOOD_WRITE_TOOL, lambda t: props(t)["restaurant_id"].pop("pattern")),
    "L004": broken(
        GOOD_WRITE_TOOL,
        lambda t: props(t).update(time={"type": "string", "description": "Start.", "enum": ["a"]}),
    ),
    "L005": broken(GOOD_WRITE_TOOL, lambda t: props(t)["party_size"].pop("minimum")),
    "L006": broken(GOOD_WRITE_TOOL, lambda t: t.pop("annotations")),
    "L007": broken(
        GOOD_WRITE_TOOL,
        lambda t: t.update(description="Create a booking at a restaurant. Errors: SLOT_TAKEN."),
    ),
    "L008": broken(
        GOOD_WRITE_TOOL,
        lambda t: t.update(description="Create a booking. Get explicit user confirmation first."),
    ),
}


def rules_hit(tools, free_text=()) -> set[str]:
    return {f.rule for f in lint(tools, free_text)}


def test_good_tools_have_no_findings():
    assert lint([GOOD_WRITE_TOOL, GOOD_READ_TOOL]) == []


def test_every_rule_has_a_case():
    assert set(CASES) == set(RULES)


@pytest.mark.parametrize("rule", sorted(CASES))
def test_rule_fires_on_its_bad_example(rule):
    assert rule in rules_hit([CASES[rule]])


def test_l003_allowlist_exempts_free_text():
    tool = broken(GOOD_READ_TOOL, lambda t: props(t)["booking_id"].pop("pattern"))
    assert "L003" in rules_hit([tool])
    assert "L003" not in rules_hit([tool], free_text=["booking_id"])


def test_l004_accepts_a_format_stated_in_the_description():
    tool = broken(
        GOOD_WRITE_TOOL,
        lambda t: props(t).update(date={"type": "string", "description": "Day, YYYY-MM-DD."}),
    )
    assert "L004" not in rules_hit([tool])


def test_missing_annotations_make_a_tool_count_as_not_read_only():
    tool = broken(GOOD_READ_TOOL, lambda t: t.pop("annotations"))
    assert {"L006", "L007", "L008"} <= rules_hit([tool])


def test_findings_carry_the_rule_severity():
    for finding in lint([CASES[rule] for rule in CASES]):
        assert finding.severity == RULES[finding.rule]


def test_rule_table_matches_docs_plan():
    rows = re.findall(r"^\| (L\d{3}) \| (error|warning) \|", PLAN.read_text(), re.MULTILINE)
    assert dict(rows) == RULES


def test_clean_variant_is_lint_clean():
    assert lint(load_variant("clean"), SERVICE_FREE_TEXT) == []


def test_original_variant_findings_are_recorded():
    findings = lint(load_variant("original"), SERVICE_FREE_TEXT)
    errors = sum(f.severity == ERROR for f in findings)
    assert (errors, len(findings) - errors) == (15, 16)
    # Every tool is flagged L006 and L007: without annotations nothing is read-only.
    for rule in ("L006", "L007"):
        assert {f.tool for f in findings if f.rule == rule} == {
            t["name"] for t in load_variant("original")
        }


def test_ablation_fixes_exactly_the_confirmation_findings():
    def keys(variant):
        return {(f.rule, f.tool) for f in lint(load_variant(variant), SERVICE_FREE_TEXT)}

    fixed = keys("original") - keys("original_confirm")
    assert fixed == {
        ("L001", "cancel_booking"),
        ("L007", "book_table"),
        ("L007", "cancel_booking"),
    }
    assert keys("original_confirm") <= keys("original")


@pytest.mark.parametrize(
    "bad_input",
    [
        {"name": "not a list"},
        [{"description": "no name"}],
        [{"name": "x", "inputSchema": {"type": "array"}}],
    ],
)
def test_malformed_input_is_rejected(bad_input):
    with pytest.raises(LintInputError):
        lint(bad_input)


def test_cli_exit_codes_and_json_output(tmp_path, capsys):
    assert main(["--variant", "clean", "--free-text", "guest_name"]) == 0
    capsys.readouterr()

    assert main(["--variant", "original", "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["errors"] == 15
    assert {"tool", "rule", "param", "severity", "message"} <= set(report["findings"][0])

    tools_file = tmp_path / "tools.json"
    tools_file.write_text(json.dumps([GOOD_READ_TOOL]))
    assert main([str(tools_file)]) == 0

    tools_file.write_text("not json")
    assert main([str(tools_file)]) == 2
    assert main(["--variant", "nope"]) == 2


def test_cli_warnings_alone_do_not_fail(tmp_path):
    tools_file = tmp_path / "tools.json"
    tools_file.write_text(json.dumps([CASES["L005"]]))
    assert main([str(tools_file)]) == 0
