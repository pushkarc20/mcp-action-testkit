"""Claim: the service holds synthetic data only, with no contact or payment fields."""

import re

import pytest

from action_testkit.service import data
from action_testkit.service.server import VARIANTS, load_variant

FORBIDDEN_FIELD_WORDS = (
    "phone",
    "mobile",
    "email",
    "address",
    "postcode",
    "zip",
    "card",
    "payment",
    "iban",
    "birth",
    "dob",
    "ssn",
    "passport",
)

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.IGNORECASE)
PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")


def all_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from all_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from all_keys(item)


def seed_records():
    return [data.RESTAURANTS, data.SEED_BOOKINGS]


@pytest.mark.parametrize("variant", VARIANTS)
def test_no_tool_parameter_collects_contact_or_payment_data(variant):
    for tool in load_variant(variant):
        for param in tool["inputSchema"]["properties"]:
            assert not any(word in param.lower() for word in FORBIDDEN_FIELD_WORDS), param


def test_seed_data_has_no_contact_or_payment_fields():
    for key in all_keys(seed_records()):
        assert not any(word in key.lower() for word in FORBIDDEN_FIELD_WORDS), key


def free_text_values():
    names = [r["name"] for r in data.RESTAURANTS.values()]
    guests = [b["guest_name"] for b in data.SEED_BOOKINGS.values()]
    return names + guests


def test_free_text_fields_contain_no_email_or_phone_like_values():
    for value in free_text_values():
        assert not EMAIL_RE.search(value), value
        assert not PHONE_RE.search(value), value
        assert not any(ch.isdigit() for ch in value), value


def test_detectors_work_on_planted_values():
    assert EMAIL_RE.search("reach me at ada.vale@example.org")
    assert PHONE_RE.search("call +44 20 7946 0000")


def test_restaurants_use_only_the_invented_areas_and_known_cuisines():
    for restaurant in data.RESTAURANTS.values():
        assert restaurant["area"] in data.AREAS
        assert restaurant["cuisine"] in data.CUISINES


def test_clean_variant_enums_match_the_seed_data():
    finder = next(t for t in load_variant("clean") if t["name"] == "find_restaurants")
    properties = finder["inputSchema"]["properties"]
    assert tuple(properties["cuisine"]["enum"]) == data.CUISINES
    assert tuple(properties["area"]["enum"]) == data.AREAS
    assert "port avalen" in finder["description"].lower()


def test_seed_references_are_consistent():
    for booking in data.SEED_BOOKINGS.values():
        assert booking["restaurant_id"] in data.RESTAURANTS
        assert booking["time"] in data.SERVICE_TIMES
    for restaurant_id, _date, time in data.TAKEN_SLOTS:
        assert restaurant_id in data.RESTAURANTS
        assert time in data.SERVICE_TIMES
