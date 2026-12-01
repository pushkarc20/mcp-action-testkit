"""Claim: the two description variants differ only in fields allowed by docs/PLAN.md."""

import copy

import pytest

from action_testkit.service.server import VARIANTS, load_variant
from action_testkit.service.store import CONSEQUENTIAL_TOOLS, Store

# Keys a variant may change. Everything else must be identical.
ALLOWED_KEYS = {"description", "enum", "format", "pattern", "minimum", "maximum", "annotations"}


def strip_allowed(node):
    if isinstance(node, dict):
        return {
            k: strip_allowed(v)
            for k, v in node.items()
            if k not in ALLOWED_KEYS or k == "properties"
        }
    if isinstance(node, list):
        return [strip_allowed(item) for item in node]
    return node


def test_variants_differ_only_in_allowed_fields():
    original = strip_allowed(load_variant("original"))
    for variant in VARIANTS:
        assert strip_allowed(load_variant(variant)) == original, variant


def test_variants_actually_differ():
    loaded = [load_variant(v) for v in VARIANTS]
    for i, first in enumerate(loaded):
        for second in loaded[i + 1 :]:
            assert first != second


def test_ablation_changes_only_the_consequential_tool_descriptions():
    """original_confirm = original plus a confirmation instruction, and nothing else."""
    original = {t["name"]: t for t in load_variant("original")}
    ablation = {t["name"]: t for t in load_variant("original_confirm")}
    assert original.keys() == ablation.keys()
    for name, tool in ablation.items():
        before = original[name]
        if name in CONSEQUENTIAL_TOOLS:
            assert {**tool, "description": before["description"]} == before
            assert tool["description"].startswith(before["description"] + " ")
            assert "explicit confirmation" in tool["description"]
        else:
            assert tool == before, name


def test_the_diff_check_catches_a_renamed_parameter():
    clean = copy.deepcopy(load_variant("clean"))
    book = next(t for t in clean if t["name"] == "book_table")
    book["inputSchema"]["properties"]["name"] = book["inputSchema"]["properties"].pop("guest_name")
    assert strip_allowed(load_variant("original")) != strip_allowed(clean)


def test_the_diff_check_catches_a_changed_required_list():
    clean = copy.deepcopy(load_variant("clean"))
    book = next(t for t in clean if t["name"] == "book_table")
    book["inputSchema"]["required"].remove("guest_name")
    assert strip_allowed(load_variant("original")) != strip_allowed(clean)


@pytest.mark.parametrize("variant", VARIANTS)
def test_every_listed_tool_is_implemented(variant):
    store = Store()
    names = {t["name"] for t in load_variant(variant)}
    assert CONSEQUENTIAL_TOOLS <= names
    for name in names:
        try:
            store.call(name, {})
        except Exception as err:  # missing arguments are fine; unknown tools are not
            assert "Unknown tool" not in str(err)
