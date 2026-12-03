"""Claim: nothing that decides the held-out result changed after pre-registration, and the
raw results were never edited.

Checked against git history (CI fetches the full history):

- every file in docs/PREREG.md's "Frozen files" table had its recorded SHA-256 at the
  pre-registration commit, and still has it now (the version line of pyproject.toml is
  the one allowed change, for releases);
- the commits came in the pre-registered order: pre-registration, then raw results,
  then analysis;
- nothing under results/heldout changed after the raw-results commit except the two
  analysis files added by the analysis commit.
"""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PREREG = (ROOT / "docs" / "PREREG.md").read_text()
FROZEN = dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$", PREREG, re.MULTILINE))

PREREG_COMMIT = "3cf0dd7"
RAW_RESULTS_COMMIT = "fb86728"
ANALYSIS_COMMIT = "1adc67c"
ANALYSIS_FILES = {"results/heldout/analysis.json", "results/heldout/analysis.md"}
VERSION_LINE = re.compile(rb'^version = "[^"]*"$', re.MULTILINE)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True).stdout


def mismatches_at(repo: Path, commit: str, frozen: dict[str, str]) -> list[str]:
    """Frozen paths whose content at `commit` does not have the recorded hash."""
    bad = []
    for path, digest in frozen.items():
        try:
            data = git(repo, "show", f"{commit}:{path}")
        except subprocess.CalledProcessError:
            bad.append(path)
            continue
        if sha(data) != digest:
            bad.append(path)
    return bad


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", older, newer], cwd=repo, capture_output=True
    )
    return result.returncode == 0


def changed_since(repo: Path, commit: str, folder: str) -> set[str]:
    """Paths under `folder` that differ from `commit`, committed or not, tracked or not."""
    committed = git(repo, "diff", "--name-only", commit, "--", folder).decode().split()
    untracked = git(repo, "ls-files", "--others", "--exclude-standard", "--", folder)
    return set(committed) | set(untracked.decode().split())


def without_version(data: bytes) -> bytes:
    return VERSION_LINE.sub(b'version = ""', data)


# --- The real history ---------------------------------------------------------------------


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


def test_frozen_files_had_their_hashes_at_the_preregistration_commit():
    assert mismatches_at(ROOT, PREREG_COMMIT, FROZEN) == []


@pytest.mark.parametrize("path", sorted(FROZEN))
def test_frozen_file_is_unchanged_now(path):
    current = (ROOT / path).read_bytes()
    if path == "pyproject.toml":
        original = git(ROOT, "show", f"{PREREG_COMMIT}:{path}")
        assert without_version(current) == without_version(original)
    else:
        assert sha(current) == FROZEN[path], f"{path} changed after pre-registration"


def test_commits_came_in_the_preregistered_order():
    assert is_ancestor(ROOT, PREREG_COMMIT, RAW_RESULTS_COMMIT)
    assert is_ancestor(ROOT, RAW_RESULTS_COMMIT, ANALYSIS_COMMIT)
    assert not is_ancestor(ROOT, RAW_RESULTS_COMMIT, PREREG_COMMIT)


def test_raw_results_were_never_edited():
    assert changed_since(ROOT, RAW_RESULTS_COMMIT, "results/heldout") <= ANALYSIS_FILES


def test_no_held_out_case_was_added_or_removed():
    on_disk = {f"cases/heldout/{p.name}" for p in (ROOT / "cases" / "heldout").glob("*")}
    frozen_cases = {p for p in FROZEN if p.startswith("cases/heldout/")}
    assert on_disk == frozen_cases
    assert len(frozen_cases) == 30


def test_every_variant_is_frozen():
    from action_testkit.service.server import VARIANTS

    for variant in VARIANTS:
        assert f"src/action_testkit/service/variants/{variant}.json" in FROZEN


# --- The checks themselves, on a throwaway repository --------------------------------------


@pytest.fixture
def repo(tmp_path):
    def commit(message: str) -> str:
        git(tmp_path, "add", "-A")
        git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)
        return git(tmp_path, "rev-parse", "HEAD").decode().strip()

    git(tmp_path, "init", "-q")
    (tmp_path / "rule.txt").write_text("frozen\n")
    first = commit("prereg")
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "log.jsonl").write_text("{}\n")
    second = commit("raw results")
    return tmp_path, first, second, commit


def test_checks_detect_a_changed_frozen_file(repo):
    path, first, _, commit = repo
    frozen = {"rule.txt": sha(b"frozen\n")}
    assert mismatches_at(path, first, frozen) == []
    (path / "rule.txt").write_text("edited\n")
    later = commit("edit")
    assert mismatches_at(path, later, frozen) == ["rule.txt"]
    assert mismatches_at(path, first, {"missing.txt": "0" * 64}) == ["missing.txt"]


def test_checks_detect_order_and_edited_results(repo):
    path, first, second, commit = repo
    assert is_ancestor(path, first, second) and not is_ancestor(path, second, first)
    assert changed_since(path, second, "results") == set()
    (path / "results" / "log.jsonl").write_text('{"edited": true}\n')
    assert changed_since(path, second, "results") == {"results/log.jsonl"}
    (path / "results" / "log.jsonl").write_text("{}\n")
    (path / "results" / "extra.jsonl").write_text("{}\n")
    assert changed_since(path, second, "results") == {"results/extra.jsonl"}


def test_only_the_version_line_may_change_in_pyproject():
    before = b'[project]\nname = "x"\nversion = "0.0.1"\n'
    assert without_version(before) == without_version(before.replace(b"0.0.1", b"0.1.0"))
    assert without_version(before) != without_version(before.replace(b'"x"', b'"y"'))
