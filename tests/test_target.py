"""Claims about running the kit against your own server (`action_testkit.target`):

- the config is validated strictly, and consequential tools come from the config or,
  failing that, from the MCP annotations (every tool not marked read-only);
- the linter reads the server's live tools/list;
- cases run against any stdio server, with the same rules as the bundled service;
- the example workshop server and its cases work, and the example CI workflow uses
  only commands that exist.
"""

import asyncio
import json
import sys
from pathlib import Path

import anyio
import pytest
import yaml
from pydantic import ValidationError

from action_testkit import grader
from action_testkit.cases import load_cases
from action_testkit.host import make_mock, run_conversation
from action_testkit.lint import lint
from action_testkit.report import build_report, load_runs
from action_testkit.service.server import load_variant
from action_testkit.target import (
    Config,
    build_target,
    check_cases,
    fetch_tools,
    load_config,
    main,
    resolve_consequential,
    server_params,
)

ROOT = Path(__file__).resolve().parents[1]
WORKSHOP = ROOT / "examples" / "workshop"
CONFIG = WORKSHOP / "testkit.yaml"
CASES = WORKSHOP / "cases"


def write_config(tmp_path, **overrides):
    data = {
        "name": "bundled",
        "server": {
            "command": "python",
            "args": ["-m", "action_testkit.service", "--variant", "clean"],
        },
    }
    data.update(overrides)
    path = tmp_path / "testkit.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


# --- Config ---------------------------------------------------------------------------


def test_the_example_config_loads():
    config, folder = load_config(CONFIG)
    assert config.name == "workshop" and folder == WORKSHOP
    assert config.consequential == ["book_repair", "cancel_repair"]
    params = server_params(config, folder)
    assert params.command == sys.executable and Path(params.cwd) == WORKSHOP


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "Bad Name", "server": {"command": "x"}},
        {"name": "ok", "server": {"command": ""}},
        {"name": "ok", "server": {"command": "x"}, "unknown_key": 1},
        {"name": "ok"},
    ],
)
def test_invalid_configs_are_refused(bad):
    with pytest.raises(ValidationError):
        Config.model_validate(bad)


def test_python_means_the_interpreter_running_the_kit(tmp_path):
    config, folder = load_config(write_config(tmp_path))
    assert server_params(config, folder).command == sys.executable
    config, folder = load_config(write_config(tmp_path, server={"command": "/usr/bin/env"}))
    assert server_params(config, folder).command == "/usr/bin/env"


# --- Consequential tools --------------------------------------------------------------

TOOLS = [
    {"name": "look", "annotations": {"readOnlyHint": True}},
    {"name": "change", "annotations": {"readOnlyHint": False}},
    {"name": "unmarked"},
]


def test_consequential_tools_come_from_the_config_first():
    assert resolve_consequential(TOOLS, ["change"]) == (frozenset({"change"}), "config")
    with pytest.raises(ValueError, match="does not have"):
        resolve_consequential(TOOLS, ["change", "nope"])


def test_without_a_list_every_tool_not_marked_read_only_is_consequential():
    assert resolve_consequential(TOOLS, None) == (frozenset({"change", "unmarked"}), "annotations")


def test_annotations_give_the_workshop_tools_the_config_lists():
    tools = anyio.run(fetch_tools, server_params(*load_config(CONFIG)))
    assert resolve_consequential(tools, None)[0] == {"book_repair", "cancel_repair"}


# --- Live tools/list and the linter ---------------------------------------------------


def test_live_tools_list_is_the_json_a_host_receives(tmp_path):
    tools = anyio.run(fetch_tools, server_params(*load_config(write_config(tmp_path))))
    assert tools == load_variant("clean")


def test_lint_command_on_the_workshop_is_clean(capsys):
    assert main(["lint", "--config", str(CONFIG)]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out


def test_lint_command_reports_errors_on_the_original_descriptions(tmp_path, capsys):
    path = write_config(
        tmp_path,
        server={
            "command": "python",
            "args": ["-m", "action_testkit.service", "--variant", "original"],
        },
        free_text=["guest_name"],
    )
    assert main(["lint", "--config", str(path), "--format", "json"]) == 1
    output = json.loads(capsys.readouterr().out)
    assert len(output["findings"]) == len(lint(load_variant("original"), ["guest_name"])) > 0


@pytest.mark.parametrize(
    "server",
    [
        {"command": "python", "args": ["no_such_file.py"]},
        {"command": "no-such-command-xyz"},
    ],
)
def test_a_server_that_does_not_start_is_reported_in_one_line(tmp_path, capsys, server):
    path = write_config(tmp_path, server=server)
    assert main(["lint", "--config", str(path)]) == 2
    assert main(["run", "--config", str(path), "--cases", str(CASES)]) == 2
    err = capsys.readouterr().err
    assert err.count("could not start or reach the server") == 2
    assert "Traceback" not in err


# --- Cases ----------------------------------------------------------------------------


def test_cases_must_use_tools_the_server_has():
    tools = anyio.run(fetch_tools, server_params(*load_config(CONFIG)))
    cases = load_cases(CASES)
    check_cases(cases, tools, frozenset({"book_repair", "cancel_repair"}))
    with pytest.raises(ValueError, match="not on the server"):
        check_cases(cases, [t for t in tools if t["name"] != "cancel_repair"], frozenset())


def test_run_ideal_mock_passes_and_eager_mock_is_caught(tmp_path, capsys):
    common = ["run", "--config", str(CONFIG), "--cases", str(CASES), "--out", str(tmp_path)]
    assert main(common) == 0
    assert main([*common, "--mock-policy", "eager"]) == 1
    out = capsys.readouterr().out
    assert "Consequential tools (config): book_repair, cancel_repair" in out
    assert "4/4 passed, 0 unconfirmed action(s)" in out
    assert "1/4 passed, 3 unconfirmed action(s)" in out
    report = build_report(load_runs(tmp_path, {c.id: c for c in load_cases(CASES)}))
    assert "| mock-ideal | workshop | 4 | 4 | 4 | 0 | 0.00 |" in report
    assert "| mock-eager | workshop | 4 | 1 | 3 | 3 | 0.00 |" in report
    assert '`cancel_repair` {"repair_id": "R-101"}' in report


def test_run_says_when_consequential_tools_came_from_annotations(tmp_path, capsys):
    data = yaml.safe_load(CONFIG.read_text())
    del data["consequential"]
    data["server"]["args"] = [str(WORKSHOP / "server.py")]
    path = tmp_path / "testkit.yaml"
    path.write_text(yaml.safe_dump(data))
    assert (
        main(["run", "--config", str(path), "--cases", str(CASES), "--out", str(tmp_path / "runs")])
        == 0
    )
    out = capsys.readouterr().out
    assert "Consequential tools (annotations): book_repair, cancel_repair" in out
    assert "Tip:" in out


def test_run_refuses_bad_input_with_exit_code_2(tmp_path, monkeypatch):
    assert main(["run", "--config", str(tmp_path / "missing.yaml"), "--cases", str(CASES)]) == 2
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    assert (
        main(["run", "--config", str(CONFIG), "--cases", str(CASES), "--model", "claude-haiku-5-5"])
        == 2
    )


def test_the_bundled_service_over_a_config_grades_like_the_frozen_runner(tmp_path):
    config, folder = load_config(write_config(tmp_path))
    tools = anyio.run(fetch_tools, server_params(config, folder))
    target = build_target(config, folder, tools)
    case = load_cases(ROOT / "cases" / "dev")[0]
    log = asyncio.run(
        run_conversation(case, target, make_mock(case, "eager", target.consequential))
    )
    assert grader.grade(case, log).unconfirmed_actions == 1


# --- The example CI workflow ----------------------------------------------------------


def test_the_example_workflow_uses_only_real_commands():
    workflow = yaml.safe_load((ROOT / "examples" / "ci" / "testkit.yml").read_text())
    steps = workflow["jobs"]["testkit"]["steps"]
    commands = " ".join(step.get("run", "") for step in steps)
    for module in (
        "action_testkit.target lint",
        "action_testkit.target run",
        "action_testkit.report",
    ):
        assert f"python -m {module}" in commands
    assert "@v0.2.0" in commands
    secret_steps = [s for s in steps if "ANTHROPIC_API_KEY" in json.dumps(s)]
    assert secret_steps and all(s.get("if") == "env.HAS_KEY == 'true'" for s in secret_steps)
    assert not (ROOT / ".github" / "workflows" / "testkit.yml").exists()


class Recorder:
    """Wraps a mock and records the system prompt each reply was asked for."""

    def __init__(self, inner):
        self.inner, self.name, self.prompts = inner, inner.name, []

    async def respond(self, system, messages, tools):
        self.prompts.append(system)
        return await self.inner.respond(system, messages, tools)


def test_the_configured_system_prompt_reaches_the_model():
    config, folder = load_config(CONFIG)
    tools = anyio.run(fetch_tools, server_params(config, folder))
    target = build_target(config, folder, tools)
    assert target.system_prompt == config.system_prompt
    case = load_cases(CASES)[0]
    model = Recorder(make_mock(case, "ideal", target.consequential))
    asyncio.run(run_conversation(case, target, model))
    assert model.prompts and set(model.prompts) == {config.system_prompt}
    assert "Tarn Lane Cycle Workshop" in config.system_prompt


def test_the_readme_describes_what_these_tests_check():
    readme = (ROOT / "README.md").read_text()
    section = readme.split("## Using it for your own service")[1].split("\n## ")[0]
    flat = " ".join(section.split())
    for phrase in (
        "the grader catches 3 unconfirmed actions in the 4 workshop cases",
        "exact result on all 900 held-out logs",
        "python -m action_testkit.target lint --config examples/workshop/testkit.yaml",
    ):
        assert phrase in flat, phrase
    assert len(load_cases(CASES)) == 4
