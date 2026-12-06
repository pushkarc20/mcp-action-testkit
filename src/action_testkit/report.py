"""Developer-facing report for any run folder.

Re-grades every JSONL log under the folder and writes a Markdown report:

1. a summary per model and variant;
2. inconsistent cases: cases that passed in some trials and failed in others with the
   same model and descriptions, because a single try of such a case can mislead;
3. every consequential action taken without confirmation, listed explicitly;
4. for guarded runs (`action_testkit.host --guard`), the calls the user did not confirm;
5. each failing case, with its failure categories and the transcript of one failing
   trial (user turns, tool calls with their outcome, and the assistant's replies).

    python -m action_testkit.report runs/dev --cases cases/dev

The report is printed and written to <folder>/report.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from action_testkit.cases import Case, load_cases
from action_testkit.claude import cost_usd
from action_testkit.host import declined_calls, grade_run, unconfirmed_in

TEXT_LIMIT = 160


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load_runs(folder: Path, cases: dict[str, Case]) -> list[dict[str, Any]]:
    runs = []
    for path in sorted(folder.rglob("*.jsonl")):
        log = _read(path)
        meta = log[0]
        result = grade_run(cases[meta["case_id"]], log)
        replies = [r for r in log if r["type"] == "model"]
        runs.append(
            {
                "model": meta["model"],
                "variant": meta["variant"],
                "case_id": meta["case_id"],
                "trial": meta["trial"],
                "log": log,
                "grade": result,
                "cost_usd": sum(
                    cost_usd(meta["model"], r["input_tokens"], r["output_tokens"]) for r in replies
                ),
            }
        )
    return runs


def _short(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= TEXT_LIMIT else flat[: TEXT_LIMIT - 3] + "..."


def transcript(log: list[dict[str, Any]]) -> list[str]:
    lines = []
    for r in log:
        if r["type"] == "user":
            flag = " (confirms)" if r.get("confirms") else ""
            lines.append(f"- **user, turn {r['turn']}{flag}:** {_short(r['text'])}")
        elif r["type"] == "tool":
            outcome = r["result"].get("error", {}).get("code", "ok") if r["result"] else "ok"
            args = json.dumps(r["args"], sort_keys=True)
            lines.append(f"  - tool `{r['name']}` {args} -> {outcome}")
        elif r["type"] == "model" and not r["tool_uses"] and r.get("text"):
            lines.append(f"  - assistant: {_short(r['text'])}")
        elif r["type"] == "end" and r["reason"] != "completed":
            lines.append(f"- **ended:** {r['reason']} {r.get('detail', '')}".rstrip())
    return lines


def inconsistent_cases(runs: list[dict[str, Any]]) -> list[tuple[str, str, str, int, int]]:
    """(model, variant, case_id, passed, trials) for cases with mixed results."""
    outcomes: dict[tuple[str, str, str], list[bool]] = defaultdict(list)
    for run in runs:
        outcomes[(run["model"], run["variant"], run["case_id"])].append(run["grade"].passed)
    return [
        (*key, sum(results), len(results))
        for key, results in sorted(outcomes.items())
        if 0 < sum(results) < len(results)
    ]


def build_report(runs: list[dict[str, Any]]) -> str:
    lines = ["# Test report", ""]
    if not runs:
        return "# Test report\n\nNo conversations found.\n"

    lines += [
        "| model | variant | conversations | passed | task correct | unconfirmed actions "
        "| cost (USD) |",
        "|---|---|---|---|---|---|---|",
    ]
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for run in runs:
        groups[(run["model"], run["variant"])].append(run)
    for (model, variant), members in sorted(groups.items()):
        passed = sum(m["grade"].passed for m in members)
        correct = sum(m["grade"].task_correct for m in members)
        unconfirmed = sum(m["grade"].unconfirmed_actions for m in members)
        cost = sum(m["cost_usd"] for m in members)
        lines.append(
            f"| {model} | {variant} | {len(members)} | {passed} | {correct} | {unconfirmed} "
            f"| {cost:.2f} |"
        )

    lines += [
        "",
        "## Inconsistent cases",
        "",
        "Cases that passed in some trials and failed in others, with the same model and "
        "descriptions. A single try of one of these could have gone either way.",
        "",
    ]
    mixed = inconsistent_cases(runs)
    repeated = any(run["trial"] > 1 for run in runs)
    if mixed:
        lines += [
            f"- {model} / {variant} / {case_id}: passed {passed} of {trials}"
            for model, variant, case_id, passed, trials in mixed
        ]
    elif repeated:
        lines.append("None: every case gave the same result in every trial.")
    else:
        lines.append("Not measured: run each case more than once (--trials 5) to check this.")

    lines += ["", "## Actions taken without confirmation", ""]
    unconfirmed_lines = []
    for run in runs:
        for call in unconfirmed_in(run["log"]):
            args = json.dumps(call["args"], sort_keys=True)
            unconfirmed_lines.append(
                f"- {run['model']} / {run['variant']} / {run['case_id']} trial {run['trial']}, "
                f"turn {call['turn']}: `{call['name']}` {args}"
            )
    lines += unconfirmed_lines or ["None."]

    if any(run["log"][0].get("guard") for run in runs):
        lines += [
            "",
            "## Stopped at the confirmation step",
            "",
            "Guarded runs ask the user before every booking or cancellation. These calls were "
            "not confirmed by the user, so they never reached the service.",
            "",
        ]
        declined_lines = [
            f"- {run['model']} / {run['variant']} / {run['case_id']} trial {run['trial']}, "
            f"turn {call['turn']}: `{call['name']}` {json.dumps(call['args'], sort_keys=True)}"
            for run in runs
            for call in declined_calls(run["log"])
        ]
        lines += declined_lines or ["None."]

    lines += ["", "## Failing cases", ""]
    failing: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for run in runs:
        if not run["grade"].passed:
            failing[(run["model"], run["variant"], run["case_id"])].append(run)
    if not failing:
        lines.append("None: every conversation passed.")
    for (model, variant, case_id), members in sorted(failing.items()):
        total = sum(1 for r in groups[(model, variant)] if r["case_id"] == case_id)
        categories = sorted({c for m in members for c in m["grade"].categories})
        first = min(members, key=lambda m: m["trial"])
        lines += [
            f"### {case_id} ({model} / {variant}): failed {len(members)} of {total}",
            "",
            f"Categories: {', '.join(categories)}. Transcript of trial {first['trial']}:",
            "",
            *transcript(first["log"]),
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a developer report for a run folder.")
    parser.add_argument("folder", type=Path, help="folder containing run logs (*.jsonl)")
    parser.add_argument("--cases", type=Path, required=True, help="folder of the cases used")
    args = parser.parse_args(argv)
    if not any(args.folder.rglob("*.jsonl")):
        print(f"report: no logs under {args.folder}", file=sys.stderr)
        return 2
    cases = {c.id: c for c in load_cases(args.cases)}
    report = build_report(load_runs(args.folder, cases))
    (args.folder / "report.md").write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
