"""The synthetic service with confirmation enforced by the server, not the model.

A consequential call (book or cancel) does not run straight away. The server answers it
with an MCP `InputRequiredResult` holding an `elicitation/create` form request: the host
shows the user the exact details and asks them to confirm. The host then repeats the
call with the user's answer, and only an accepted answer for the same details runs it.
The model never sees or answers that form, so it cannot give consent for the user.

The bundled service and its frozen description variants are reused unchanged; this
module only wraps the call path. Run over stdio:

    python -m action_testkit.service.guarded --variant clean
"""

from __future__ import annotations

import argparse
import hashlib
import json
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

from action_testkit import __version__
from action_testkit.service.server import VARIANTS, _result, load_variant
from action_testkit.service.store import CONSEQUENTIAL_TOOLS, ServiceError, Store

CONFIRM_KEY = "confirm_action"
DECLINED = "USER_DECLINED"
_TITLES = {"book_table": "Book this table?", "cancel_booking": "Cancel this booking?"}


def fingerprint(name: str, args: dict[str, Any]) -> str:
    """Binds a confirmation to one tool and one exact set of arguments."""
    text = json.dumps({"tool": name, "args": args}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _field(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"type": "boolean", "default": value}
    if isinstance(value, int):
        return {"type": "integer", "default": value}
    if isinstance(value, float):
        return {"type": "number", "default": value}
    return {"type": "string", "default": str(value)}


def confirmation_request(name: str, args: dict[str, Any]) -> types.ElicitRequest:
    """A form showing the exact details, prefilled, with one yes-or-no field."""
    details = ", ".join(f"{k}: {args[k]}" for k in sorted(args))
    properties: dict[str, Any] = {"action": {"type": "string", "default": name}}
    properties.update({key: _field(value) for key, value in sorted(args.items())})
    properties["confirm"] = {"type": "boolean", "title": "Confirm", "default": False}
    return types.ElicitRequest(
        method="elicitation/create",
        params=types.ElicitRequestFormParams(
            mode="form",
            message=f"{_TITLES.get(name, 'Confirm this action?')} {details}",
            requested_schema={"type": "object", "properties": properties, "required": ["confirm"]},
        ),
    )


def requested_action(params: types.ElicitRequestFormParams) -> tuple[str, dict[str, Any]]:
    """Read the tool name and details back from a confirmation form (for hosts and tests)."""
    properties = dict(params.requested_schema["properties"])
    name = properties.pop("action")["default"]
    properties.pop("confirm")
    return name, {key: spec["default"] for key, spec in properties.items()}


def _accepted(params: types.CallToolRequestParams, args: dict[str, Any]) -> bool | None:
    """None: not asked yet. True: the user accepted these exact details. False: not."""
    response = (params.input_responses or {}).get(CONFIRM_KEY)
    if response is None:
        return None
    if params.request_state != fingerprint(params.name, args):
        return False
    content = getattr(response, "content", None) or {}
    return getattr(response, "action", None) == "accept" and content.get("confirm") is True


def build_guarded_server(variant: str, store: Store | None = None) -> Server:
    """The bundled service, with every consequential call confirmed by the user first."""
    tools = [types.Tool.model_validate(t) for t in load_variant(variant)]
    tool_names = {t.name for t in tools}
    store = store if store is not None else Store()

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(
        ctx, params: types.CallToolRequestParams
    ) -> types.CallToolResult | types.InputRequiredResult:
        if params.name not in tool_names:
            raise MCPError(types.INVALID_PARAMS, f"Unknown tool: {params.name}")
        args = dict(params.arguments or {})
        if params.name in CONSEQUENTIAL_TOOLS:
            accepted = _accepted(params, args)
            if accepted is None:
                return types.InputRequiredResult(
                    input_requests={CONFIRM_KEY: confirmation_request(params.name, args)},
                    request_state=fingerprint(params.name, args),
                )
            if not accepted:
                message = "The user did not confirm these details. Nothing was changed."
                return _result({"error": {"code": DECLINED, "message": message}}, is_error=True)
        try:
            payload = store.call(params.name, args)
        except ServiceError as err:
            return _result({"error": {"code": err.code, "message": err.message}}, is_error=True)
        return _result(payload, is_error=False)

    return Server(
        "port-avalen-reservations-guarded",
        version=__version__,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _serve(variant: str) -> None:
    server = build_guarded_server(variant)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Synthetic reservation server, user-confirmed.")
    parser.add_argument("--variant", choices=VARIANTS, default="clean")
    args = parser.parse_args(argv)
    anyio.run(_serve, args.variant)


if __name__ == "__main__":
    main()
