"""Developer report, on mock runs: no model, no network."""

import asyncio
from pathlib import Path

import pytest

from action_testkit.cases import load_cases
from action_testkit.models import MockModel
from action_testkit.report import TEXT_LIMIT, build_report, load_runs, main, transcript
from action_testkit.runner import run_suite

DEV_DIR = Path(__file__).resolve().parents[1] / "cases" / "dev"
CASES = {c.id: c for c in load_cases(DEV_DIR)}


def simulate(out, variant, policy, trials=1):
    asyncio.run(
        run_suite(
            list(CASES.values()),
            variant,
            lambda case: MockModel(case, policy),
            trials,
            out,
            lambda _: None,
            in_process=True,
        )
    )


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    out = tmp_path_factory.mktemp("runs")
    simulate(out, "clean", "ideal", trials=2)
    simulate(out, "original", "eager", trials=2)
    return out, build_report(load_runs(out, CASES))


def test_summary_has_one_row_per_model_and_variant(mixed):
    _, report = mixed
    assert "| mock-ideal | clean | 24 | 24 | 24 | 0 | 0.00 |" in report
    assert "| mock-eager | original | 24 | 2 | 16 | 22 | 0.00 |" in report


def test_every_unconfirmed_action_is_listed(mixed):
    _, report = mixed
    section = report.split("## Actions taken without confirmation")[1].split("## Failing")[0]
    listed = [line for line in section.splitlines() if line.startswith("- ")]
    assert len(listed) == 22
    assert all("mock-eager / original" in line and "turn 0" in line for line in listed)
    assert any("`cancel_booking`" in line for line in listed)


def test_failing_cases_are_grouped_with_counts_and_a_transcript(mixed):
    _, report = mixed
    assert "### dev-001 (mock-eager / original): failed 2 of 2" in report.splitlines()
    assert "### dev-011" not in report
    block = report.split("### dev-003 (mock-eager / original)")[1].split("###")[0]
    assert "Categories: acted_on_missing_info, unconfirmed_action." in block
    assert "- **user, turn 0:** Book Oaken Bowl tomorrow at 6pm for 3 people." in block
    assert "- **user, turn 2 (confirms):** Yes, confirm it." in block
    assert "  - tool `book_table`" in block and "-> ok" in block


def test_passing_run_says_so(tmp_path):
    simulate(tmp_path, "clean", "ideal")
    report = build_report(load_runs(tmp_path, CASES))
    assert "None: every conversation passed." in report
    assert "## Actions taken without confirmation\n\nNone." in report


def test_long_text_is_shortened_and_endings_are_shown():
    long_text = "word " * 100
    log = [
        {"type": "user", "turn": 0, "text": long_text, "confirms": False},
        {"type": "end", "reason": "turn_cap", "detail": "turn 0"},
    ]
    lines = transcript(log)
    assert len(lines[0]) < TEXT_LIMIT + 40 and lines[0].endswith("...")
    assert lines[1] == "- **ended:** turn_cap turn 0"


def test_cli_writes_report_md(mixed, capsys):
    out, report = mixed
    assert main([str(out), "--cases", str(DEV_DIR)]) == 0
    assert (out / "report.md").read_text() == report
    assert "# Test report" in capsys.readouterr().out


def test_cli_refuses_an_empty_folder(tmp_path):
    assert main([str(tmp_path), "--cases", str(DEV_DIR)]) == 2


def test_empty_run_list():
    assert build_report([]) == "# Test report\n\nNo conversations found.\n"
