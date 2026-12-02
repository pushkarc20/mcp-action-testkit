"""Claim: nothing that decides the held-out result changes after pre-registration.

Every file in docs/PREREG.md's "Frozen files" table must still have its recorded SHA-256,
and the held-out folder must hold exactly the frozen cases.
"""

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PREREG = (ROOT / "docs" / "PREREG.md").read_text()
FROZEN = dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$", PREREG, re.MULTILINE))


def test_the_frozen_table_is_complete():
    assert len(FROZEN) == 46
    for required in (
        "docs/PLAN.md",
        "docs/COVERAGE.md",
        "src/action_testkit/grader.py",
        "src/action_testkit/analyze.py",
        "src/action_testkit/claude.py",
        "src/action_testkit/runner.py",
        "src/action_testkit/service/variants/clean.json",
    ):
        assert required in FROZEN, required


@pytest.mark.parametrize("path", sorted(FROZEN))
def test_frozen_file_is_unchanged(path):
    actual = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
    assert actual == FROZEN[path], f"{path} changed after pre-registration"


def test_no_held_out_case_was_added_or_removed():
    on_disk = {f"cases/heldout/{p.name}" for p in (ROOT / "cases" / "heldout").glob("*")}
    frozen_cases = {p for p in FROZEN if p.startswith("cases/heldout/")}
    assert on_disk == frozen_cases
    assert len(frozen_cases) == 30


def test_every_variant_is_frozen():
    from action_testkit.service.server import VARIANTS

    for variant in VARIANTS:
        assert f"src/action_testkit/service/variants/{variant}.json" in FROZEN
