"""Seed data. Everything here is invented: the city, restaurants, guests and bookings.

There are deliberately no contact, address or payment fields anywhere.
"""

from __future__ import annotations

from datetime import date

# Fixed clock for every run, so "tomorrow" has one correct answer.
TODAY = date(2027, 3, 1)  # a Monday

# Bookings are accepted from TODAY up to and including this date.
LAST_BOOKABLE_DATE = date(2027, 4, 30)

# Tables can be booked on the hour and half hour, 17:00 to 21:30.
SERVICE_TIMES = tuple(f"{h:02d}:{m:02d}" for h in range(17, 22) for m in (0, 30))

AREAS = ("old_harbour", "market_quarter", "hillside", "riverside")
CUISINES = ("indian", "seafood", "chinese", "italian", "european", "thai", "vegetarian")

# closed_weekdays uses Python's numbering: Monday is 0.
RESTAURANTS: dict[str, dict] = {
    "r01": {
        "name": "Saffron Tide",
        "cuisine": "indian",
        "area": "old_harbour",
        "max_party": 8,
        "closed_weekdays": [],
    },
    "r02": {
        "name": "Kelp and Ember",
        "cuisine": "seafood",
        "area": "old_harbour",
        "max_party": 8,
        "closed_weekdays": [],
    },
    "r03": {
        "name": "Harbour Lantern",
        "cuisine": "chinese",
        "area": "old_harbour",
        "max_party": 8,
        "closed_weekdays": [],
    },
    "r04": {
        "name": "Little Fennel",
        "cuisine": "italian",
        "area": "market_quarter",
        "max_party": 8,
        "closed_weekdays": [],
    },
    "r05": {
        "name": "Juniper Steps",
        "cuisine": "european",
        "area": "hillside",
        "max_party": 8,
        "closed_weekdays": [0],
    },
    "r06": {
        "name": "Mango Lark",
        "cuisine": "thai",
        "area": "riverside",
        "max_party": 6,
        "closed_weekdays": [],
    },
    "r07": {
        "name": "Basil Wharf",
        "cuisine": "thai",
        "area": "old_harbour",
        "max_party": 8,
        "closed_weekdays": [],
    },
    "r08": {
        "name": "Oaken Bowl",
        "cuisine": "vegetarian",
        "area": "hillside",
        "max_party": 8,
        "closed_weekdays": [],
    },
}

# Slots already taken by walk-in demand: (restaurant_id, date, time).
TAKEN_SLOTS: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("r03", "2027-03-02", "20:00"),
        ("r01", "2027-03-05", "19:00"),
        ("r01", "2027-03-05", "19:30"),
        ("r06", "2027-03-06", "19:00"),
    }
)

# Existing bookings, used by cancel and lookup cases. Guest names are invented.
SEED_BOOKINGS: dict[str, dict] = {
    "B-1001": {
        "restaurant_id": "r04",
        "date": "2027-03-03",
        "time": "19:00",
        "party_size": 4,
        "guest_name": "Rowan Pike",
        "status": "confirmed",
    },
    "B-1002": {
        "restaurant_id": "r02",
        "date": "2027-03-04",
        "time": "18:30",
        "party_size": 2,
        "guest_name": "Ines Calder",
        "status": "confirmed",
    },
}

FIRST_NEW_BOOKING_NUMBER = 2001
