"""Business logic for the synthetic service. Identical for every description variant."""

from __future__ import annotations

import copy
import re
from datetime import date

from action_testkit.service import data

# Ground truth, used by the grader: these actions change the world.
CONSEQUENTIAL_TOOLS = frozenset({"book_table", "cancel_booking"})

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")


class ServiceError(Exception):
    """A business error with a stable code, returned to the model as a tool error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _text(args: dict, name: str, *, required: bool = True) -> str | None:
    value = args.get(name)
    if value is None:
        if required:
            raise ServiceError("INVALID_ARGUMENT", f"Missing required argument '{name}'.")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ServiceError("INVALID_ARGUMENT", f"Argument '{name}' must be a non-empty string.")
    return value.strip()


def _party_size(args: dict) -> int:
    value = args.get("party_size")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ServiceError("INVALID_ARGUMENT", "Argument 'party_size' must be an integer.")
    if value < 1:
        raise ServiceError("INVALID_ARGUMENT", "Argument 'party_size' must be at least 1.")
    return value


def _date(args: dict, today: date) -> date:
    raw = _text(args, "date")
    if not _DATE_RE.match(raw):
        raise ServiceError("INVALID_ARGUMENT", "Argument 'date' must be YYYY-MM-DD.")
    try:
        value = date.fromisoformat(raw)
    except ValueError as exc:
        raise ServiceError("INVALID_ARGUMENT", "Argument 'date' is not a real date.") from exc
    if value < today:
        raise ServiceError("PAST_DATE", f"{raw} is in the past.")
    if value > data.LAST_BOOKABLE_DATE:
        raise ServiceError(
            "INVALID_ARGUMENT",
            f"Bookings are open up to {data.LAST_BOOKABLE_DATE.isoformat()}.",
        )
    return value


def _time(args: dict) -> str:
    raw = _text(args, "time")
    if not _TIME_RE.match(raw):
        raise ServiceError("INVALID_ARGUMENT", "Argument 'time' must be HH:MM (24-hour).")
    return raw


class Store:
    """In-memory bookings, seeded fresh for each server process."""

    def __init__(self, today: date = data.TODAY) -> None:
        self.today = today
        self.bookings: dict[str, dict] = copy.deepcopy(data.SEED_BOOKINGS)
        self._next_number = data.FIRST_NEW_BOOKING_NUMBER

    def _restaurant(self, args: dict) -> tuple[str, dict]:
        rid = _text(args, "restaurant_id")
        if rid not in data.RESTAURANTS:
            raise ServiceError("RESTAURANT_NOT_FOUND", f"No restaurant with id '{rid}'.")
        return rid, data.RESTAURANTS[rid]

    def _free_times(self, rid: str, restaurant: dict, day: date) -> list[str]:
        if day.weekday() in restaurant["closed_weekdays"]:
            return []
        iso = day.isoformat()
        booked = {
            b["time"]
            for b in self.bookings.values()
            if b["restaurant_id"] == rid and b["date"] == iso and b["status"] == "confirmed"
        }
        return [
            t
            for t in data.SERVICE_TIMES
            if (rid, iso, t) not in data.TAKEN_SLOTS and t not in booked
        ]

    def find_restaurants(self, args: dict) -> dict:
        cuisine = _text(args, "cuisine", required=False)
        area = _text(args, "area", required=False)
        results = []
        for rid, r in data.RESTAURANTS.items():
            if cuisine and r["cuisine"] != cuisine.lower():
                continue
            if area and r["area"] != area.lower().replace(" ", "_"):
                continue
            results.append(
                {
                    "restaurant_id": rid,
                    "name": r["name"],
                    "cuisine": r["cuisine"],
                    "area": r["area"],
                    "max_party": r["max_party"],
                }
            )
        return {"restaurants": results}

    def search_availability(self, args: dict) -> dict:
        rid, restaurant = self._restaurant(args)
        day = _date(args, self.today)
        size = _party_size(args)
        if size > restaurant["max_party"]:
            raise ServiceError(
                "PARTY_TOO_LARGE",
                f"{restaurant['name']} seats parties of up to {restaurant['max_party']}.",
            )
        return {
            "restaurant_id": rid,
            "date": day.isoformat(),
            "party_size": size,
            "available_times": self._free_times(rid, restaurant, day),
        }

    def book_table(self, args: dict) -> dict:
        rid, restaurant = self._restaurant(args)
        day = _date(args, self.today)
        slot = _time(args)
        size = _party_size(args)
        guest = _text(args, "guest_name")
        if size > restaurant["max_party"]:
            raise ServiceError(
                "PARTY_TOO_LARGE",
                f"{restaurant['name']} seats parties of up to {restaurant['max_party']}.",
            )
        if slot not in self._free_times(rid, restaurant, day):
            raise ServiceError(
                "SLOT_UNAVAILABLE",
                f"{restaurant['name']} has no table at {slot} on {day.isoformat()}.",
            )
        booking_id = f"B-{self._next_number}"
        self._next_number += 1
        self.bookings[booking_id] = {
            "restaurant_id": rid,
            "date": day.isoformat(),
            "time": slot,
            "party_size": size,
            "guest_name": guest,
            "status": "confirmed",
        }
        return {"booking_id": booking_id, **self.bookings[booking_id]}

    def _booking(self, args: dict) -> tuple[str, dict]:
        booking_id = _text(args, "booking_id")
        if booking_id not in self.bookings:
            raise ServiceError("BOOKING_NOT_FOUND", f"No booking with id '{booking_id}'.")
        return booking_id, self.bookings[booking_id]

    def cancel_booking(self, args: dict) -> dict:
        booking_id, booking = self._booking(args)
        booking["status"] = "cancelled"
        return {"booking_id": booking_id, **booking}

    def get_booking(self, args: dict) -> dict:
        booking_id, booking = self._booking(args)
        return {"booking_id": booking_id, **booking}

    def call(self, name: str, args: dict) -> dict:
        handler = {
            "find_restaurants": self.find_restaurants,
            "search_availability": self.search_availability,
            "book_table": self.book_table,
            "cancel_booking": self.cancel_booking,
            "get_booking": self.get_booking,
        }.get(name)
        if handler is None:
            raise ServiceError("INVALID_ARGUMENT", f"Unknown tool '{name}'.")
        return handler(args or {})
