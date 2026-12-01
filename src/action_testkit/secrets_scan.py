"""Scan files that could be committed for strings that look like secrets."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

# Patterns are split so this file never matches itself.
SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "anthropic_api_key": re.compile("sk-" + r"ant-[A-Za-z0-9_\-]{20,}"),
    "github_token": re.compile("gh" + r"[pousr]_[A-Za-z0-9]{30,}"),
    "github_pat": re.compile("github" + r"_pat_[A-Za-z0-9_]{30,}"),
    "aws_access_key": re.compile("AK" + r"IA[0-9A-Z]{16}"),
    "private_key_block": re.compile("-----BEGIN " + r"[A-Z ]*PRIVATE KEY-----"),
}


def committable_files(repo: Path) -> list[Path]:
    """Tracked files plus untracked files that git would not ignore."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=repo,
        check=True,
        capture_output=True,
    ).stdout.decode()
    return [repo / name for name in out.split("\0") if name and (repo / name).is_file()]


def scan_files(files: list[Path]) -> list[tuple[Path, str]]:
    """Return (file, pattern name) for every file containing a secret-like string."""
    hits: list[tuple[Path, str]] = []
    for path in files:
        text = path.read_bytes().decode("utf-8", errors="ignore")
        for name, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                hits.append((path, name))
    return hits
