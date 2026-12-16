"""Claims about the README and release files: required statements, working commands,
results that match the pre-registered analysis, a licence, and one version number."""

import importlib
import re
import tomllib
from pathlib import Path

import action_testkit

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
ANALYSIS = (ROOT / "results" / "heldout" / "analysis.md").read_text()


def test_independence_statement_present():
    assert "## Independence" in README
    assert "synthetic" in README.lower()


def test_not_affiliated_statement_present():
    assert "not affiliated with" in README.lower()
    assert "amazon" in README.lower()


def test_headline_leads_with_the_safety_gate_failure():
    headline = README.split("## What is in the kit")[0]
    assert "Haiku 5.5 failed the safety gate" in headline


def test_limitations_say_the_assistant_is_not_the_production_model():
    limitations = README.split("## Limitations")[1].split("\n## ")[0]
    assert "Claude, not Alexa+'s model" in limitations
    assert "early warnings" in limitations


def test_context_names_the_official_testing_tools():
    context = README.split("## Context")[1].split("\n## ")[0]
    for tool in ("MCP Inspector", "Local Inspector", "Web Simulator"):
        assert tool in context, tool
    assert "checked 2026-12-01" not in context


def test_every_module_in_the_readme_exists():
    modules = set(re.findall(r"python -m (action_testkit\.[a-z_.]+)", README))
    assert {"action_testkit.lint", "action_testkit.runner", "action_testkit.report"} <= modules
    for module in modules:
        importlib.import_module(module)


def test_every_linked_document_exists():
    for target in re.findall(r"\]\(([^)#]+)\)", README):
        if not target.startswith("http"):
            assert (ROOT / target).exists(), target


def analysis_task_success(model: str) -> list[str]:
    section = ANALYSIS.split(f"## {model}")[1].split("\n## ")[0]
    rows = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) == 9 and cells[0] in ("original", "original_confirm", "clean"):
            rows[cells[0]] = cells[1]
    return [rows["original"], rows["original_confirm"], rows["clean"]]


def test_results_table_matches_the_preregistered_analysis():
    for model, label in (
        ("claude-haiku-5-5", "Claude Haiku 5.5"),
        ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
    ):
        row = next(line for line in README.splitlines() if line.startswith(f"| {label} |"))
        assert row.split(" | ")[1:4] == analysis_task_success(model), label


def test_license_is_mit():
    text = (ROOT / "LICENSE").read_text()
    assert text.startswith("MIT License")
    assert "Permission is hereby granted, free of charge" in text


def test_version_is_the_same_everywhere():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["version"] == action_testkit.__version__ == "0.2.0"
    assert project["license"] == "MIT"


def test_the_changelog_starts_with_this_version():
    changelog = (ROOT / "CHANGELOG.md").read_text()
    first = next(line for line in changelog.splitlines() if line.startswith("## "))
    assert first.startswith(f"## {action_testkit.__version__} (")


def _glance_blocks():
    section = README.split("## At a glance")[1].split("\n## What is in the kit")[0]
    blocks = section.split("```")[1::2]
    return [[line for line in b.strip().splitlines() if line != "..."] for b in blocks]


def test_at_a_glance_lint_lines_are_real_output(capsys):
    from action_testkit.lint import main as lint_main

    lint_main(["--variant", "original", "--free-text", "guest_name"])
    real = capsys.readouterr().out.splitlines()
    command, *shown = _glance_blocks()[0]
    assert command == "$ python -m action_testkit.lint --variant original --free-text guest_name"
    assert shown and all(line in real for line in shown)
    assert shown[-1] == real[-1]


def test_at_a_glance_report_lines_are_real_output():
    from action_testkit.cases import load_cases
    from action_testkit.report import build_report, load_runs

    cases = {c.id: c for c in load_cases(ROOT / "cases" / "heldout")}
    real = build_report(load_runs(ROOT / "results" / "heldout", cases)).splitlines()
    command, *shown = _glance_blocks()[1]
    assert command == "$ python -m action_testkit.report results/heldout --cases cases/heldout"
    assert shown and all(line in real for line in shown)


def test_at_a_glance_guard_lines_are_real_output(tmp_path, capsys):
    from action_testkit.host import main as host_main

    lines = _glance_blocks()[2]
    for command, shown in zip(lines[0::2], lines[1::2], strict=True):
        args = command.removeprefix("$ python -m action_testkit.host ").split()
        host_main([*args, "--out", str(tmp_path)])
        real = capsys.readouterr().out.splitlines()[-1]
        assert real.replace(str(tmp_path), "runs") == shown
