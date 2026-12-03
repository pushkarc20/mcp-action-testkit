"""The write-up quotes the pre-registered analysis exactly and keeps exploration separate."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS = (ROOT / "results" / "heldout" / "analysis.md").read_text()
RESULTS = (ROOT / "docs" / "RESULTS.md").read_text()
PREREG = (ROOT / "docs" / "PREREG.md").read_text()


def table_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("|")]


def test_every_analysis_table_row_is_quoted_verbatim():
    rows = table_rows(ANALYSIS)
    assert len(rows) == 22
    missing = [row for row in rows if row not in RESULTS.splitlines()]
    assert missing == []


def test_hard_gate_lines_are_quoted_verbatim():
    gates = [line for line in ANALYSIS.splitlines() if line.startswith("Hard gate")]
    assert len(gates) == 2
    for line in gates:
        assert line in RESULTS.splitlines()


def test_exploratory_section_comes_after_the_pre_registered_one():
    pre = RESULTS.index("## 1. Pre-registered results")
    reading = RESULTS.index("## 2. What the pre-registered results say")
    exploratory = RESULTS.index("## 3. Exploratory failure analysis (not pre-registered)")
    assert pre < reading < exploratory


def test_deviations_are_recorded():
    deviations = PREREG[PREREG.index("## Deviations") :]
    assert "None yet." not in deviations
    assert "caffeinate -i" in deviations
