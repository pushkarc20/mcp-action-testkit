"""Claim: the README carries the independence and non-affiliation statements."""

from pathlib import Path

README = (Path(__file__).resolve().parents[1] / "README.md").read_text()


def test_independence_statement_present():
    assert "## Independence" in README
    assert "synthetic" in README.lower()


def test_not_affiliated_statement_present():
    assert "not affiliated with" in README.lower()
    assert "amazon" in README.lower()
