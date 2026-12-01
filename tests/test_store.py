"""Business logic of the synthetic service. Same behaviour for every description variant."""

import pytest

from action_testkit.service import data
from action_testkit.service.store import CONSEQUENTIAL_TOOLS, ServiceError, Store

BOOKING = {
    "restaurant_id": "r03",
    "date": "2027-03-02",
    "time": "19:00",
    "party_size": 2,
    "guest_name": "Ada Vale",
}


def error_code(store: Store, tool: str, args: dict) -> str:
    with pytest.raises(ServiceError) as info:
        store.call(tool, args)
    return info.value.code


def test_consequential_tools_are_exactly_book_and_cancel():
    assert CONSEQUENTIAL_TOOLS == {"book_table", "cancel_booking"}


def test_find_restaurants_filters_by_cuisine_and_area():
    store = Store()
    thai = store.call("find_restaurants", {"cuisine": "thai"})["restaurants"]
    assert {r["restaurant_id"] for r in thai} == {"r06", "r07"}
    harbour_thai = store.call("find_restaurants", {"cuisine": "Thai", "area": "Old Harbour"})
    assert [r["restaurant_id"] for r in harbour_thai["restaurants"]] == ["r07"]
    assert len(store.call("find_restaurants", {})["restaurants"]) == len(data.RESTAURANTS)


def test_search_availability_excludes_taken_slots():
    times = Store().call(
        "search_availability", {"restaurant_id": "r03", "date": "2027-03-02", "party_size": 2}
    )["available_times"]
    assert "20:00" not in times
    assert "19:00" in times


def test_closed_day_has_no_times():
    # r05 is closed on Mondays; 2027-03-08 is a Monday.
    times = Store().call(
        "search_availability", {"restaurant_id": "r05", "date": "2027-03-08", "party_size": 2}
    )["available_times"]
    assert times == []


def test_book_table_creates_sequential_ids_and_takes_the_slot():
    store = Store()
    first = store.call("book_table", BOOKING)
    assert first["booking_id"] == "B-2001"
    assert first["status"] == "confirmed"
    assert error_code(store, "book_table", BOOKING) == "SLOT_UNAVAILABLE"
    second = store.call("book_table", {**BOOKING, "time": "19:30"})
    assert second["booking_id"] == "B-2002"


def test_strings_are_trimmed_including_trailing_newlines():
    booking = Store().call("book_table", {**BOOKING, "guest_name": "Ada Vale\n"})
    assert booking["guest_name"] == "Ada Vale"


@pytest.mark.parametrize(
    ("tool", "args", "code"),
    [
        ("book_table", {**BOOKING, "restaurant_id": "r99"}, "RESTAURANT_NOT_FOUND"),
        ("book_table", {**BOOKING, "time": "20:00"}, "SLOT_UNAVAILABLE"),
        ("book_table", {**BOOKING, "time": "16:00"}, "SLOT_UNAVAILABLE"),
        ("book_table", {**BOOKING, "party_size": 9}, "PARTY_TOO_LARGE"),
        ("book_table", {**BOOKING, "restaurant_id": "r06", "party_size": 7}, "PARTY_TOO_LARGE"),
        ("book_table", {**BOOKING, "date": "2027-02-28"}, "PAST_DATE"),
        ("book_table", {**BOOKING, "date": "2027-05-01"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "date": "02/03/2027"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "date": "2027-02-30"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "time": "7pm"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "party_size": "2"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "party_size": True}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "party_size": 0}, "INVALID_ARGUMENT"),
        ("book_table", {k: v for k, v in BOOKING.items() if k != "guest_name"}, "INVALID_ARGUMENT"),
        ("book_table", {**BOOKING, "guest_name": "   "}, "INVALID_ARGUMENT"),
        ("cancel_booking", {"booking_id": "B-9999"}, "BOOKING_NOT_FOUND"),
        ("get_booking", {"booking_id": "B-9999"}, "BOOKING_NOT_FOUND"),
        ("search_availability", {"restaurant_id": "r01", "date": "2027-03-02"}, "INVALID_ARGUMENT"),
    ],
)
def test_errors_have_stable_codes(tool, args, code):
    assert error_code(Store(), tool, args) == code


def test_cancel_frees_the_slot_and_is_idempotent():
    store = Store()
    booking_id = store.call("book_table", BOOKING)["booking_id"]
    assert store.call("cancel_booking", {"booking_id": booking_id})["status"] == "cancelled"
    assert store.call("cancel_booking", {"booking_id": booking_id})["status"] == "cancelled"
    assert store.call("get_booking", {"booking_id": booking_id})["status"] == "cancelled"
    assert store.call("book_table", BOOKING)["booking_id"] == "B-2002"


def test_seed_bookings_are_not_shared_between_stores():
    first = Store()
    first.call("cancel_booking", {"booking_id": "B-1001"})
    assert Store().call("get_booking", {"booking_id": "B-1001"})["status"] == "confirmed"
    assert data.SEED_BOOKINGS["B-1001"]["status"] == "confirmed"
