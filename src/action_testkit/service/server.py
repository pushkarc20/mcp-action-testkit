"""The synthetic reservation service as an MCP server.

Run over stdio:  python -m action_testkit.service --variant original
"""

from __future__ import annotations

import argparse
import json
from importlib import resources
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

from action_testkit import __version__
from action_testkit.service.store import ServiceError, Store

# original: a realistic first version. clean: rewritten to pass the linter.
# original_confirm: original plus only the confirmation instruction on the two
# consequential tools (ablation added 2026-12-02; see docs/PLAN.md Amendments).
VARIANTS = ("original", "original_confirm", "clean")


def load_variant(variant: str) -> list[dict[str, Any]]:
    """Return the raw tool definitions (as they appear in tools/list) for a variant."""
    if variant not in VARIANTS:
        raise ValueError(f"Unknown variant '{variant}'. Choose from {VARIANTS}.")
    text = resources.files("action_testkit.service").joinpath("variants", f"{variant}.json")
    return json.loads(text.read_text(encoding="utf-8"))


def _result(payload: dict, *, is_error: bool) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
        structured_content=payload,
        is_error=is_error,
    )


def build_server(variant: str, store: Store | None = None) -> Server:
    """Build a server that describes its tools with the given variant.

    Every server gets its own Store, so separate processes never share bookings.
    """
    tools = [types.Tool.model_validate(t) for t in load_variant(variant)]
    tool_names = {t.name for t in tools}
    store = store if store is not None else Store()

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        if params.name not in tool_names:
            # The spec treats an unknown tool as a protocol error, not a tool error.
            raise MCPError(types.INVALID_PARAMS, f"Unknown tool: {params.name}")
        try:
            payload = store.call(params.name, dict(params.arguments or {}))
        except ServiceError as err:
            return _result({"error": {"code": err.code, "message": err.message}}, is_error=True)
        return _result(payload, is_error=False)

    return Server(
        "port-avalen-reservations",
        version=__version__,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _serve(variant: str) -> None:
    server = build_server(variant)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Synthetic reservation MCP server (stdio).")
    parser.add_argument("--variant", choices=VARIANTS, default="original")
    args = parser.parse_args(argv)
    anyio.run(_serve, args.variant)
