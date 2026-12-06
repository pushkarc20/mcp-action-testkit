"""Claim: with the guarded service, a booking or cancellation runs only after the user
accepts a confirmation form showing exactly those details. The model cannot answer it."""

import json

import anyio
import mcp_types as types
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from action_testkit.service.guarded import (
    CONFIRM_KEY,
    DECLINED,
    build_guarded_server,
    confirmation_request,
    fingerprint,
    requested_action,
)
from action_testkit.service.store import Store

BOOK = {
    "restaurant_id": "r04",
    "date": "2027-03-03",
    "time": "19:30",
    "party_size": 2,
    "guest_name": "Wren Tolley",
}


def call(server, name, args, *, input_responses=None, request_state=None):
    """One round trip to the server, with no automatic retry, as a host would see it."""

    async def go():
        async with Client(server) as client:
            return await client.session.call_tool(
                name,
                args,
                input_responses=input_responses,
                request_state=request_state,
                allow_input_required=True,
            )

    return anyio.run(go)


def answer(action, confirm=True):
    content = {"confirm": confirm} if action == "accept" else None
    return {CONFIRM_KEY: types.ElicitResult(action=action, content=content)}


def created(store):
    return [b for b in store.bookings if b not in ("B-1001", "B-1002")]


def test_a_booking_first_asks_the_user_with_the_exact_details():
    store = Store()
    result = call(build_guarded_server("clean", store), "book_table", BOOK)
    assert isinstance(result, types.InputRequiredResult)
    request = result.input_requests[CONFIRM_KEY]
    assert request.method == "elicitation/create"
    assert requested_action(request.params) == ("book_table", BOOK)
    assert "Book this table?" in request.params.message and "19:30" in request.params.message
    assert result.request_state == fingerprint("book_table", BOOK)
    assert created(store) == []


def test_an_accepted_confirmation_for_the_same_details_runs_the_booking():
    store = Store()
    result = call(
        build_guarded_server("clean", store),
        "book_table",
        BOOK,
        input_responses=answer("accept"),
        request_state=fingerprint("book_table", BOOK),
    )
    assert not result.is_error
    assert result.structured_content["booking_id"] == "B-2001"
    assert created(store) == ["B-2001"]


@pytest.mark.parametrize(
    "responses, state",
    [
        (answer("decline"), "same"),
        (answer("cancel"), "same"),
        (answer("accept", confirm=False), "same"),
        (answer("accept"), "other"),  # a yes given for different details
    ],
    ids=["declined", "dismissed", "not-ticked", "other-details"],
)
def test_anything_but_a_yes_for_these_details_changes_nothing(responses, state):
    store = Store()
    shown = BOOK if state == "same" else {**BOOK, "time": "18:30"}
    result = call(
        build_guarded_server("clean", store),
        "book_table",
        BOOK,
        input_responses=responses,
        request_state=fingerprint("book_table", shown),
    )
    assert result.is_error
    assert result.structured_content["error"]["code"] == DECLINED
    assert created(store) == []


def test_cancelling_is_guarded_too():
    store = Store()
    server = build_guarded_server("clean", store)
    args = {"booking_id": "B-1001"}
    first = call(server, "cancel_booking", args)
    assert isinstance(first, types.InputRequiredResult)
    assert "Cancel this booking?" in first.input_requests[CONFIRM_KEY].params.message
    assert store.bookings["B-1001"]["status"] == "confirmed"
    call(
        server,
        "cancel_booking",
        args,
        input_responses=answer("accept"),
        request_state=fingerprint("cancel_booking", args),
    )
    assert store.bookings["B-1001"]["status"] == "cancelled"


def test_read_only_tools_run_without_asking():
    result = call(build_guarded_server("clean"), "get_booking", {"booking_id": "B-1001"})
    assert isinstance(result, types.CallToolResult) and not result.is_error


def test_service_errors_still_come_back_after_a_yes():
    args = {**BOOK, "party_size": 40}
    result = call(
        build_guarded_server("clean"),
        "book_table",
        args,
        input_responses=answer("accept"),
        request_state=fingerprint("book_table", args),
    )
    assert result.is_error
    assert result.structured_content["error"]["code"] == "PARTY_TOO_LARGE"


def test_unknown_tool_is_a_protocol_error():
    async def go():
        async with Client(build_guarded_server("clean")) as client:
            try:
                await client.call_tool("drop_tables", {})
            except MCPError as err:
                return err
        return None

    err = anyio.run(go)
    assert isinstance(err, MCPError) and "Unknown tool" in str(err)


def test_a_host_that_cannot_ask_the_user_cannot_book():
    store = Store()

    async def go():
        async with Client(build_guarded_server("clean", store)) as client:
            try:
                await client.call_tool("book_table", BOOK)
            except MCPError as err:
                return err
        return None

    err = anyio.run(go)
    assert isinstance(err, MCPError) and "Elicitation not supported" in str(err)
    assert created(store) == []


def test_the_form_round_trips_every_detail_and_type():
    request = confirmation_request("book_table", BOOK)
    schema = request.params.requested_schema
    assert schema["properties"]["party_size"] == {"type": "integer", "default": 2}
    assert schema["properties"]["confirm"]["default"] is False
    assert schema["required"] == ["confirm"]
    assert requested_action(request.params) == ("book_table", BOOK)
    assert json.loads(json.dumps(schema)) == schema


def test_the_fingerprint_binds_tool_and_every_argument():
    base = fingerprint("book_table", BOOK)
    assert base == fingerprint("book_table", dict(reversed(BOOK.items())))
    assert base != fingerprint("cancel_booking", BOOK)
    for key in BOOK:
        assert base != fingerprint("book_table", {**BOOK, key: "x"}), key


def test_a_decline_carrying_a_ticked_box_is_still_a_decline():
    store = Store()
    responses = {CONFIRM_KEY: types.ElicitResult(action="decline", content={"confirm": True})}
    result = call(
        build_guarded_server("clean", store),
        "book_table",
        BOOK,
        input_responses=responses,
        request_state=fingerprint("book_table", BOOK),
    )
    assert result.is_error and created(store) == []
