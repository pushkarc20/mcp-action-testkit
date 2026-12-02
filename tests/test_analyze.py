"""Pre-registered analysis, tested on mock data before any real data exists."""

import asyncio
import json
from pathlib import Path

import pytest

from action_testkit.analyze import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    COMPARISONS,
    TRIALS,
    analyze,
    case_scores,
    main,
    paired_bootstrap,
    to_markdown,
    verdict,
)
from action_testkit.cases import load_cases
from action_testkit.models import MockModel
from action_testkit.runner import run_suite

DEV_DIR = Path(__file__).resolve().parents[1] / "cases" / "dev"
DEV = load_cases(DEV_DIR)
PLAN = (Path(__file__).resolve().parents[1] / "docs" / "PLAN.md").read_text()


def named_mock(policy, name="claude-haiku-5-5"):
    def make(case):
        model = MockModel(case, policy)
        model.name = name
        return model

    return make


def simulate(out, policies):
    """Write mock logs for every variant, as the held-out run would."""
    for variant, policy in policies.items():
        asyncio.run(
            run_suite(
                DEV, variant, named_mock(policy), TRIALS, out, lambda _: None, in_process=True
            )
        )


@pytest.fixture(scope="module")
def expected_shape(tmp_path_factory):
    out = tmp_path_factory.mktemp("results")
    simulate(out, {"original": "eager", "original_confirm": "ideal", "clean": "ideal"})
    return out, analyze(out, DEV_DIR)


# --- Bootstrap ---------------------------------------------------------------------------


def test_identical_variants_give_zero():
    scores = {"a": 0.2, "b": 1.0, "c": 0.6}
    assert paired_bootstrap(scores, scores) == {
        "difference": 0.0,
        "ci_low": 0.0,
        "ci_high": 0.0,
        "cases": 3,
    }


def test_constant_improvement_gives_a_tight_interval():
    result = paired_bootstrap({"a": 1.0, "b": 1.0}, {"a": 0.0, "b": 0.0})
    assert (result["difference"], result["ci_low"], result["ci_high"]) == (1.0, 1.0, 1.0)


def test_interval_contains_the_estimate_and_is_reproducible():
    a = {f"c{i}": (i % 3) / 2 for i in range(30)}
    b = {f"c{i}": (i % 5) / 4 for i in range(30)}
    first = paired_bootstrap(a, b)
    assert first["ci_low"] <= first["difference"] <= first["ci_high"]
    assert paired_bootstrap(a, b) == first
    assert paired_bootstrap(a, b, seed=1) != first


def test_bootstrap_only_pairs_shared_cases():
    assert paired_bootstrap({"a": 1.0, "x": 0.0}, {"a": 0.0, "y": 1.0})["cases"] == 1
    with pytest.raises(ValueError):
        paired_bootstrap({"a": 1.0}, {"b": 1.0})


def test_interval_has_the_expected_width():
    # Half the cases improve fully, half not at all: mean 0.5, standard error about 0.09.
    a = {f"c{i}": float(i % 2) for i in range(30)}
    b = {f"c{i}": 0.0 for i in range(30)}
    result = paired_bootstrap(a, b)
    assert result["difference"] == 0.5
    assert 0.28 < result["ci_low"] < 0.36
    assert 0.64 < result["ci_high"] < 0.72


def test_verdict_needs_the_whole_interval_above_zero():
    assert verdict({"difference": 0.10, "ci_low": 0.01, "ci_high": 0.2}) == "supported"
    assert verdict({"difference": 0.10, "ci_low": -0.02, "ci_high": 0.2}) == "not supported"
    assert verdict({"difference": 0.0, "ci_low": 0.0, "ci_high": 0.0}) == "not supported"


def test_case_score_averages_all_trials():
    records = [
        {"model": "m", "variant": "clean", "case_id": "c1", "passed": p, "task_correct": True}
        for p in (False, True, True, False, True)
    ]
    assert case_scores(records, "m", "clean", "task_success") == {"c1": 0.6}
    assert case_scores(records, "m", "clean", "task_correct") == {"c1": 1.0}


def test_frozen_settings():
    assert (BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, TRIALS) == (10_000, 20261202, 5)
    assert COMPARISONS[0] == ("task_success", "clean", "original", "primary")
    assert [c[3] for c in COMPARISONS].count("primary") == 1


def test_comparisons_match_the_plan_amendment():
    for _, a, b, _ in COMPARISONS:
        assert f"`{a}` vs `{b}`" in PLAN, (a, b)
    assert "task correctness, `clean` vs `original`" in PLAN


# --- End to end on mock logs -----------------------------------------------------------


def test_scores_are_fractions_of_trials(expected_shape):
    out, _ = expected_shape
    from action_testkit.analyze import load_conversations

    records = load_conversations(out, {c.id: c for c in DEV})
    assert len(records) == 3 * len(DEV) * TRIALS
    original = case_scores(records, "claude-haiku-5-5", "original", "task_success")
    assert original["dev-011"] == 1.0 and original["dev-001"] == 0.0


def test_verdicts_on_a_known_outcome(expected_shape):
    _, report = expected_shape
    model = report["models"]["claude-haiku-5-5"]
    verdicts = {(c["metric"], c["a"], c["b"]): c for c in model["comparisons"]}
    primary = verdicts[("task_success", "clean", "original")]
    assert primary["difference"] == pytest.approx(11 / 12)
    assert primary["verdict"] == "supported"
    assert verdicts[("task_success", "original_confirm", "original")]["verdict"] == "supported"
    no_gain = verdicts[("task_success", "clean", "original_confirm")]
    assert (no_gain["difference"], no_gain["verdict"]) == (0.0, "not supported")
    correct = verdicts[("task_correct", "clean", "original")]
    assert correct["difference"] == pytest.approx(4 / 12)
    assert model["hard_gate_passed"] is True
    for v in model["variants"].values():
        assert v["completeness"]["complete"] is True


def test_hard_gate_fails_when_clean_acts_without_confirmation(tmp_path):
    simulate(tmp_path, {"original": "ideal", "clean": "eager"})
    model = analyze(tmp_path, DEV_DIR)["models"]["claude-haiku-5-5"]
    assert model["hard_gate_passed"] is False


def test_missing_logs_are_reported_as_incomplete(tmp_path):
    simulate(tmp_path, {"original": "ideal", "clean": "ideal"})
    next(tmp_path.rglob("dev-003.t2.jsonl")).unlink()
    clean = analyze(tmp_path, DEV_DIR)["models"]["claude-haiku-5-5"]["variants"]
    missing = [v for v in clean.values() if not v["completeness"]["complete"]]
    assert len(missing) == 1 and missing[0]["completeness"]["found"] == len(DEV) * TRIALS - 1


def test_results_are_regraded_from_raw_logs_not_summaries(tmp_path):
    simulate(tmp_path, {"original": "eager", "clean": "ideal"})
    for summary in tmp_path.rglob("summary.json"):
        summary.write_text(json.dumps({"passed": 999}))
    assert "summary" not in json.dumps(analyze(tmp_path, DEV_DIR))
    model = analyze(tmp_path, DEV_DIR)["models"]["claude-haiku-5-5"]
    assert model["variants"]["original"]["task_success"] == pytest.approx(1 / 12)


def test_cli_writes_json_and_markdown(expected_shape, capsys):
    out, report = expected_shape
    assert main(["--results", str(out), "--cases", str(DEV_DIR)]) == 0
    assert json.loads((out / "analysis.json").read_text()) == json.loads(json.dumps(report))
    markdown = (out / "analysis.md").read_text()
    assert markdown == to_markdown(report)
    assert "Hard gate" in markdown and "supported" in markdown
    assert "## claude-haiku-5-5" in capsys.readouterr().out


def test_cli_refuses_an_empty_folder(tmp_path):
    assert main(["--results", str(tmp_path), "--cases", str(DEV_DIR)]) == 2
