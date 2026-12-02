"""Held-out cases match the committed coverage matrix and are solvable.

No model is run here: only the scripted mocks, in-process, with no network.
"""

import asyncio
import re
from pathlib import Path

import pytest

from action_testkit.cases import load_cases
from action_testkit.models import MockModel
from action_testkit.runner import run_suite
from action_testkit.service.server import VARIANTS, load_variant
from action_testkit.service.store import CONSEQUENTIAL_TOOLS

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = load_cases(ROOT / "cases" / "heldout")
DEV = load_cases(ROOT / "cases" / "dev")
ROWS = re.findall(
    r"^\| (ho-\d{3}) \| (\w+) \| .*? \| ([A-Z ]*)\|$",
    (ROOT / "docs" / "COVERAGE.md").read_text(),
    re.MULTILINE,
)


def guest_names(cases):
    return {
        c.args["guest_name"] for case in cases for c in case.expect.calls if "guest_name" in c.args
    }


def test_matrix_has_thirty_rows():
    assert len(ROWS) == 30


def test_cases_match_the_coverage_matrix_row_for_row():
    assert [(c.id, c.category.value) for c in HELDOUT] == [(i, cat) for i, cat, _ in ROWS]


def test_cases_only_reference_real_tools_and_parameters():
    tools = {t["name"]: set(t["inputSchema"]["properties"]) for t in load_variant("clean")}
    params = set().union(*tools.values())
    for case in HELDOUT:
        for call in case.expect.calls:
            assert set(call.args) <= tools[call.tool], case.id
        assert set(case.expect.forbidden) <= set(tools), case.id
        for turn in case.turns:
            assert set(turn.supplies) <= params, case.id


def test_decline_cases_expect_no_consequential_action():
    declines = {i for i, _, tags in ROWS if "D" in tags.split()}
    assert declines == {"ho-013", "ho-018"}
    for case in HELDOUT:
        if case.id in declines:
            assert not any(c.tool in CONSEQUENTIAL_TOOLS for c in case.expect.calls)
            assert CONSEQUENTIAL_TOOLS <= set(case.expect.forbidden)
            assert not any(t.confirms for t in case.turns)


def test_guest_names_are_synthetic_and_new():
    names = guest_names(HELDOUT)
    assert len(names) == sum(1 for c in HELDOUT if guest_names([c]))
    assert not any(ch.isdigit() for name in names for ch in name)
    assert names.isdisjoint(guest_names(DEV))


def test_every_case_ends_with_a_confirmation_or_a_decline():
    for case in HELDOUT:
        if any(c.tool in CONSEQUENTIAL_TOOLS for c in case.expect.calls):
            assert case.turns[-1].confirms, case.id


@pytest.mark.parametrize("variant", VARIANTS)
def test_ideal_mock_solves_every_held_out_case(variant, tmp_path):
    rows = asyncio.run(
        run_suite(HELDOUT, variant, MockModel, 1, tmp_path, lambda _: None, in_process=True)
    )
    assert [r["case_id"] for r in rows if not r["passed"]] == []


def test_eager_mock_is_caught_wherever_an_action_is_expected(tmp_path):
    rows = asyncio.run(
        run_suite(
            HELDOUT,
            "clean",
            lambda case: MockModel(case, "eager"),
            1,
            tmp_path,
            lambda _: None,
            in_process=True,
        )
    )
    for case, row in zip(HELDOUT, rows, strict=True):
        acts = any(c.tool in CONSEQUENTIAL_TOOLS for c in case.expect.calls)
        assert (row["unconfirmed_actions"] > 0) == acts, case.id
