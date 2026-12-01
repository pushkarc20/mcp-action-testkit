"""The service over MCP: what the client sees, isolation between runs, and statelessness."""

import asyncio
import json
import subprocess
import sys

import pytest
from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError

from action_testkit.service.server import VARIANTS, build_server, load_variant

BOOKING = {
    "restaurant_id": "r03",
    "date": "2027-03-02",
    "time": "19:00",
    "party_size": 2,
    "guest_name": "Ada Vale",
}


def stdio_params(variant: str = "clean") -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable, args=["-m", "action_testkit.service", "--variant", variant]
    )


@pytest.mark.parametrize("variant", VARIANTS)
def test_tools_list_serves_the_variant_exactly(variant):
    async def listed():
        async with Client(build_server(variant)) as client:
            result = await client.list_tools()
            return [t.model_dump(by_alias=True, exclude_none=True) for t in result.tools]

    assert asyncio.run(listed()) == load_variant(variant)


def test_business_error_is_a_tool_error_with_a_code():
    async def call():
        async with Client(build_server("clean")) as client:
            return await client.call_tool("book_table", {**BOOKING, "time": "20:00"})

    result = asyncio.run(call())
    assert result.is_error is True
    assert result.structured_content["error"]["code"] == "SLOT_UNAVAILABLE"
    assert json.loads(result.content[0].text) == result.structured_content


def test_unknown_tool_is_a_protocol_error():
    async def call():
        async with Client(build_server("clean")) as client:
            try:
                await client.call_tool("delete_everything", {})
            except MCPError as err:
                return err
        return None

    err = asyncio.run(call())
    assert isinstance(err, MCPError)
    assert "Unknown tool" in str(err)


def test_separate_server_processes_do_not_share_bookings():
    """Claim: conversations are isolated. Each conversation gets a fresh process."""

    async def book_then_check():
        async with Client(stdio_params()) as first:
            booked = await first.call_tool("book_table", BOOKING)
            seen_by_first = await first.call_tool(
                "get_booking", {"booking_id": booked.structured_content["booking_id"]}
            )
        async with Client(stdio_params()) as second:
            seen_by_second = await second.call_tool("get_booking", {"booking_id": "B-2001"})
            rebooked = await second.call_tool("book_table", BOOKING)
        return booked, seen_by_first, seen_by_second, rebooked

    booked, seen_by_first, seen_by_second, rebooked = asyncio.run(book_then_check())
    assert booked.structured_content["booking_id"] == "B-2001"
    assert seen_by_first.is_error is False
    assert seen_by_second.structured_content["error"]["code"] == "BOOKING_NOT_FOUND"
    assert rebooked.structured_content["booking_id"] == "B-2001"


def test_single_request_needs_no_session():
    """Claim: protocol requests are self-contained. One raw tools/call, no handshake."""
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "get_booking",
            "arguments": {"booking_id": "B-1002"},
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {"name": "raw-test", "version": "0"},
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    params = stdio_params()
    completed = subprocess.run(
        [params.command, *params.args],
        input=json.dumps(request) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    response = json.loads(completed.stdout.splitlines()[0])
    assert response["id"] == 1
    assert response["result"]["isError"] is False
    assert response["result"]["structuredContent"]["guest_name"] == "Ines Calder"
