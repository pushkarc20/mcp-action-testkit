"""Claim: no committable file contains an API key or token, and .env is never committed."""

import subprocess
from pathlib import Path

import pytest

from action_testkit.secrets_scan import SECRET_PATTERNS, committable_files, scan_files

REPO = Path(__file__).resolve().parents[1]

# Fake secrets built at runtime so they never appear in a file.
FAKE_SECRETS = {
    "anthropic_api_key": "sk-" + "ant-" + "a" * 40,
    "github_token": "gh" + "p_" + "b" * 36,
    "github_pat": "github" + "_pat_" + "c" * 40,
    "aws_access_key": "AK" + "IA" + "D" * 16,
    "private_key_block": "-----BEGIN " + "RSA PRIVATE KEY-----",
}


def test_every_pattern_has_a_fake_secret():
    assert set(FAKE_SECRETS) == set(SECRET_PATTERNS)


def test_repo_has_no_secrets():
    hits = scan_files(committable_files(REPO))
    assert hits == [], f"Secret-like strings found: {hits}"


@pytest.mark.parametrize("name", sorted(FAKE_SECRETS))
def test_scanner_detects_planted_secret(tmp_path, name):
    planted = tmp_path / "config.py"
    planted.write_text(f"KEY = '{FAKE_SECRETS[name]}'\n")
    assert scan_files([planted]) == [(planted, name)]


def test_scanner_ignores_clean_file(tmp_path):
    clean = tmp_path / "ok.py"
    clean.write_text("ANTHROPIC_API_KEY = None\n")
    assert scan_files([clean]) == []


def test_dotenv_is_gitignored():
    result = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=REPO)
    assert result.returncode == 0, ".env must be ignored by git"


def test_dotenv_example_is_committable_and_empty():
    assert subprocess.run(["git", "check-ignore", "-q", ".env.example"], cwd=REPO).returncode == 1
    for line in (REPO / ".env.example").read_text().splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            assert value == "", f"{key} must have no value in .env.example"
