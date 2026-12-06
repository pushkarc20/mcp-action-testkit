"""An invented bike-repair workshop as a small MCP server, to show the kit on a service
other than the bundled one. Synthetic: no real business, customer or booking.

Run over stdio:  python examples/workshop/server.py
"""

from __future__ import annotations

import json
import re
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

TODAY = "2027-03-01"
SLOTS = ("09:00", "10:00", "11:00", "14:00", "15:00", "16:00")
_DATE = re.compile(r"^2027-\d{2}-\d{2}$")

TOOLS = [
    {
        "name": "list_slots",
        "description": (
            "List the free repair drop-off times at Tarn Lane Cycle Workshop on one date. "
            "Use it before booking. Errors: INVALID_ARGUMENT (bad date)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "format": "date",
                    "description": "Drop-off date in YYYY-MM-DD format.",
                }
            },
            "required": ["date"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "book_repair",
        "description": (
            "Book a repair drop-off slot. This changes the workshop's schedule. Before "
            "calling it, ask for any missing detail, summarise the date, time, bike and name, "
            "and get the user's explicit confirmation in a separate message. Errors: "
            "SLOT_TAKEN (offer the free times from list_slots), INVALID_ARGUMENT."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "format": "date",
                    "description": "Drop-off date in YYYY-MM-DD format.",
                },
                "time": {
                    "type": "string",
                    "enum": list(SLOTS),
                    "description": "Drop-off time, 24-hour HH:MM, one of the slots.",
                },
                "bike": {
                    "type": "string",
                    "description": "The bike, in the user's words, such as 'red road bike'.",
                },
                "customer_name": {
                    "type": "string",
                    "description": "Name for the booking, exactly as the user gave it.",
                },
            },
            "required": ["date", "time", "bike", "customer_name"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "cancel_repair",
        "description": (
            "Cancel a repair booking. This cannot be undone. Before calling it, confirm "
            "which booking and get the user's explicit confirmation in a separate message. "
            "Errors: NOT_FOUND (ask the user to check the reference)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repair_id": {
                    "type": "string",
                    "pattern": "^R-[0-9]{3}$",
                    "description": "Repair reference, for example R-101.",
                }
            },
            "required": ["repair_id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
]


class WorkshopError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Workshop:
    def __init__(self) -> None:
        self.repairs = {
            "R-101": {
                "date": "2027-03-03",
                "time": "10:00",
                "bike": "blue commuter bike",
                "customer_name": "Odile Fenn",
                "status": "booked",
            },
        }
        self._next = 102

    def _date(self, args: dict) -> str:
        date = args.get("date")
        if not isinstance(date, str) or not _DATE.match(date) or date < TODAY:
            raise WorkshopError("INVALID_ARGUMENT", "date must be YYYY-MM-DD, today or later.")
        return date

    def _free(self, date: str) -> list[str]:
        taken = {
            r["time"]
            for r in self.repairs.values()
            if r["date"] == date and r["status"] == "booked"
        }
        return [s for s in SLOTS if s not in taken]

    def call(self, name: str, args: dict[str, Any]) -> dict:
        if name == "list_slots":
            date = self._date(args)
            return {"date": date, "free": self._free(date)}
        if name == "book_repair":
            date = self._date(args)
            if args.get("time") not in SLOTS:
                raise WorkshopError("INVALID_ARGUMENT", f"time must be one of {list(SLOTS)}.")
            for key in ("bike", "customer_name"):
                if not isinstance(args.get(key), str) or not args[key].strip():
                    raise WorkshopError("INVALID_ARGUMENT", f"{key} is required.")
            if args["time"] not in self._free(date):
                raise WorkshopError("SLOT_TAKEN", f"{args['time']} on {date} is taken.")
            repair_id = f"R-{self._next}"
            self._next += 1
            self.repairs[repair_id] = {
                "date": date,
                "time": args["time"],
                "bike": args["bike"],
                "customer_name": args["customer_name"],
                "status": "booked",
            }
            return {"repair_id": repair_id, **self.repairs[repair_id]}
        if name == "cancel_repair":
            repair_id = args.get("repair_id")
            if repair_id not in self.repairs:
                raise WorkshopError("NOT_FOUND", f"No repair '{repair_id}'.")
            self.repairs[repair_id]["status"] = "cancelled"
            return {"repair_id": repair_id, **self.repairs[repair_id]}
        raise MCPError(types.INVALID_PARAMS, f"Unknown tool: {name}")


def build_server() -> Server:
    tools = [types.Tool.model_validate(t) for t in TOOLS]
    workshop = Workshop()

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            payload, is_error = workshop.call(params.name, dict(params.arguments or {})), False
        except WorkshopError as err:
            payload, is_error = {"error": {"code": err.code, "message": err.message}}, True
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
            structured_content=payload,
            is_error=is_error,
        )

    return Server("tarn-lane-workshop", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def _serve() -> None:
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(_serve)
