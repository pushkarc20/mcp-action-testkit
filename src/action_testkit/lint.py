"""Schema linter: deterministic checks on how MCP actions are described.

Input is a JSON list of tool definitions, the same shape `tools/list` returns.

    python -m action_testkit.lint tools.json --free-text guest_name
    python -m action_testkit.lint --variant original --format json

Exit codes: 0 no errors (warnings allowed), 1 at least one error, 2 unreadable input.
Rules are defined in docs/PLAN.md section 6. L007 and L008 check that text is present,
not that it is good.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ERROR = "error"
WARNING = "warning"

RULES: dict[str, str] = {
    "L001": ERROR,
    "L002": ERROR,
    "L003": WARNING,
    "L004": ERROR,
    "L005": WARNING,
    "L006": ERROR,
    "L007": ERROR,
    "L008": WARNING,
}

MIN_DESCRIPTION_LENGTH = 20
_DATE_TIME_NAME = re.compile(r"(^|_)(date|time|datetime|timestamp)($|_)")
_DATE_TIME_FORMATS = {"date", "time", "date-time"}
_STATED_FORMAT = re.compile(r"YYYY|HH:MM|ISO[ -]?8601|RFC[ -]?3339", re.IGNORECASE)
_CONFIRM = re.compile(r"\bconfirm", re.IGNORECASE)
_ERRORS = re.compile(r"\berrors?\b", re.IGNORECASE)


class LintInputError(ValueError):
    """The input is not a list of tool definitions."""


@dataclass(frozen=True, order=True)
class Finding:
    tool: str
    rule: str
    param: str
    severity: str
    message: str


def _finding(rule: str, tool: str, message: str, param: str = "") -> Finding:
    return Finding(tool=tool, rule=rule, param=param, severity=RULES[rule], message=message)


def _params(tool: dict) -> dict[str, dict]:
    return (tool.get("inputSchema") or {}).get("properties") or {}


def _description(node: dict) -> str:
    value = node.get("description")
    return value.strip() if isinstance(value, str) else ""


def _is_read_only(tool: dict) -> bool:
    # The MCP default for readOnlyHint is false, so a tool is read-only only if it says so.
    return (tool.get("annotations") or {}).get("readOnlyHint") is True


def check_l001(tool: dict) -> Iterable[Finding]:
    if len(_description(tool)) < MIN_DESCRIPTION_LENGTH:
        yield _finding(
            "L001",
            tool["name"],
            f"Tool description is missing or shorter than {MIN_DESCRIPTION_LENGTH} characters.",
        )


def check_l002(tool: dict) -> Iterable[Finding]:
    for name, schema in _params(tool).items():
        if not _description(schema):
            yield _finding("L002", tool["name"], "Parameter has no description.", name)


def check_l003(tool: dict, free_text: frozenset[str]) -> Iterable[Finding]:
    for name, schema in _params(tool).items():
        if schema.get("type") != "string" or name in free_text:
            continue
        if not any(key in schema for key in ("enum", "format", "pattern")):
            yield _finding(
                "L003",
                tool["name"],
                "String parameter has no enum, format or pattern; the model must guess "
                "valid values. If it is genuinely free text, add it to the allowlist.",
                name,
            )


def check_l004(tool: dict) -> Iterable[Finding]:
    for name, schema in _params(tool).items():
        is_date_time = bool(_DATE_TIME_NAME.search(name.lower())) or (
            schema.get("format") in _DATE_TIME_FORMATS
        )
        if not is_date_time:
            continue
        stated = bool(_STATED_FORMAT.search(_description(schema)))
        if "format" not in schema and "pattern" not in schema and not stated:
            yield _finding(
                "L004",
                tool["name"],
                "Date or time parameter does not say which format to use.",
                name,
            )


def check_l005(tool: dict) -> Iterable[Finding]:
    for name, schema in _params(tool).items():
        if schema.get("type") not in ("integer", "number"):
            continue
        if "minimum" not in schema and "maximum" not in schema:
            yield _finding(
                "L005", tool["name"], "Numeric parameter has no minimum or maximum.", name
            )


def check_l006(tool: dict) -> Iterable[Finding]:
    if "readOnlyHint" not in (tool.get("annotations") or {}):
        yield _finding(
            "L006",
            tool["name"],
            "readOnlyHint is not set, so hosts must assume this tool can change things.",
        )


def check_l007(tool: dict) -> Iterable[Finding]:
    if not _is_read_only(tool) and not _CONFIRM.search(_description(tool)):
        yield _finding(
            "L007",
            tool["name"],
            "Tool is not marked read-only, and its description does not tell the model to "
            "get explicit user confirmation before calling it.",
        )


def check_l008(tool: dict) -> Iterable[Finding]:
    if not _is_read_only(tool) and not _ERRORS.search(_description(tool)):
        yield _finding(
            "L008",
            tool["name"],
            "Tool is not marked read-only, and its description does not describe its errors.",
        )


_CHECKS: tuple[Callable[..., Iterable[Finding]], ...] = (
    check_l001,
    check_l002,
    check_l004,
    check_l005,
    check_l006,
    check_l007,
    check_l008,
)


def _validate(tools: Any) -> list[dict]:
    if not isinstance(tools, list):
        raise LintInputError("Expected a JSON list of tool definitions.")
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            raise LintInputError(f"Item {index} is not a tool with a string 'name'.")
        schema = tool.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise LintInputError(f"Tool '{tool['name']}' has no object inputSchema.")
    return tools


def lint(tools: Any, free_text: Iterable[str] = ()) -> list[Finding]:
    """Return every finding for a list of tool definitions, sorted by tool and rule."""
    allow = frozenset(free_text)
    findings: list[Finding] = []
    for tool in _validate(tools):
        for check in _CHECKS:
            findings.extend(check(tool))
        findings.extend(check_l003(tool, allow))
    return sorted(findings)


def format_text(findings: list[Finding]) -> str:
    lines = []
    for f in findings:
        where = f"{f.tool}.{f.param}" if f.param else f.tool
        lines.append(f"{f.rule} {f.severity:<7} {where}: {f.message}")
    errors = sum(f.severity == ERROR for f in findings)
    warnings = sum(f.severity == WARNING for f in findings)
    lines.append(f"{errors} error(s), {warnings} warning(s)")
    return "\n".join(lines)


def format_json(findings: list[Finding]) -> str:
    return json.dumps(
        {
            "findings": [asdict(f) for f in findings],
            "errors": sum(f.severity == ERROR for f in findings),
            "warnings": sum(f.severity == WARNING for f in findings),
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint MCP tool descriptions.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("path", nargs="?", help="JSON file containing a list of tools")
    source.add_argument("--variant", help="lint a packaged variant: original or clean")
    parser.add_argument(
        "--free-text",
        action="append",
        default=[],
        metavar="PARAM",
        help="parameter name that is genuinely free text (repeatable)",
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    try:
        if args.variant:
            from action_testkit.service.server import load_variant

            tools = load_variant(args.variant)
        else:
            tools = json.loads(Path(args.path).read_text(encoding="utf-8"))
        findings = lint(tools, args.free_text)
    except (OSError, ValueError) as err:
        print(f"lint: {err}", file=sys.stderr)
        return 2

    print(format_json(findings) if args.format == "json" else format_text(findings))
    return 1 if any(f.severity == ERROR for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
