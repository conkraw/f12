"""Synthetic Last Admin cells. No clinical records or source screenshots."""
from copy import deepcopy
import json

import pytest

from medication_admin import (
    DOSE_ADMIN_KEY, parse_dose_admin, validate_dose_admin,
)


STAMP = "11/04/26 0915"


@pytest.mark.parametrize("source,expected", [
    ("0.125 mg at " + STAMP, "0.125 mg"),
    ("Given 0.125 mg at " + STAMP, "0.125 mg"),
    ("Given: 0.125mg at " + STAMP, "0.125 mg"),
    (" GIVEN\t.5\u00a0mg AT " + STAMP, ".5 mg"),
    ("12.5 mcg at " + STAMP, "12.5 mcg"),
    ("12.5 µg at " + STAMP, "12.5 µg"),
    ("12.5 ug at " + STAMP, "12.5 ug"),
    ("1,000 units at " + STAMP, "1,000 units"),
    ("4 mEq at " + STAMP, "4 mEq"),
    ("0.25 mmol at " + STAMP, "0.25 mmol"),
    ("2 g at " + STAMP, "2 g"),
    ("0.75 mL at " + STAMP, "0.75 mL"),
    ("0 mg at " + STAMP, "0 mg"),
])
def test_only_documented_amount_and_timestamp_are_saved(source, expected):
    value = parse_dose_admin(source)
    assert DOSE_ADMIN_KEY == "dose_admin"
    assert value == {"dose": expected, "time": STAMP, "status": "given"}
    validate_dose_admin(value)


@pytest.mark.parametrize("stamp", ["11/04/2026 09:15", "11/04/26 9:15 AM", "11/04/26 0915 EST"])
def test_supported_documented_timestamp_spellings_remain_unchanged(stamp):
    value = parse_dose_admin("Given 0.125 mg at " + stamp)
    assert value["status"] == "given" and value["time"] == stamp
    validate_dose_admin(value)


@pytest.mark.parametrize("source,status", [
    ("Held", "held"), ("Held by provider", "held"),
    ("Not given", "not_given"), ("Not administered", "not_administered"),
    ("Refused", "refused"), ("Missed", "missed"),
    ("Stopped", "stopped"), ("Paused", "paused"),
    ("Discontinued", "discontinued"),
])
def test_nongiven_events_never_carry_an_administered_amount(source, status):
    for stamp in ("", STAMP):
        value = parse_dose_admin(source + (" at " + stamp if stamp else ""))
        assert value == {"dose": "", "time": stamp, "status": status}
        validate_dose_admin(value)


@pytest.mark.parametrize("source", [
    "0.125 mg", "Given 0.125 mg", "Given at " + STAMP,
    "0.0125 mg/kg at " + STAMP,
    "0.125 mg/hr at " + STAMP,
    "0.0125 mg/kg/hr at " + STAMP,
    "1 mg/mL at " + STAMP,
    "1-2 mg at " + STAMP,
    "1,2 mg at " + STAMP,
    "-1 mg at " + STAMP,
    "1e-3 mg at " + STAMP,
    "0.125 mg / 0.25 mL at " + STAMP,
    "Given 0.125 mg at 11/31/26 0915",
    "Given 0.125 mg at 11/04/26 2561",
    "0.125 mg at " + STAMP + " at 11/04/26 1015",
    "0.125 mg at " + STAMP + " and 0.25 mg at 11/04/26 1015",
    "0.125 mg by PRIVATE_CLINICIAN at " + STAMP,
    "0.125 mg at " + STAMP + " by PRIVATE_CLINICIAN",
    "Not given 0.125 mg at " + STAMP,
    "Held by PRIVATE_CLINICIAN at " + STAMP,
    "Rate/Dose Change 0.125 mg at " + STAMP,
    "New Bag 0.125 mg at " + STAMP,
])
def test_ambiguous_cells_are_not_partially_parsed_or_saved(source):
    value = parse_dose_admin(source)
    assert value == {"dose": "", "time": "", "status": "unreadable"}
    assert "PRIVATE_CLINICIAN" not in json.dumps(value)
    validate_dose_admin(value)


@pytest.mark.parametrize("source", ["", " ", "-", "--"])
def test_empty_last_admin_is_unavailable(source):
    value = parse_dose_admin(source)
    assert value == {"dose": "", "time": "", "status": "unavailable"}
    validate_dose_admin(value)


@pytest.mark.parametrize("value", [
    None,
    {},
    {"dose": "0.125 mg", "time": STAMP},
    {"dose": "0.125 mg", "time": STAMP, "status": "given", "provider": "PRIVATE_CLINICIAN"},
    {"dose": "0.125 mg", "time": "", "status": "given"},
    {"dose": "0.0125 mg/kg", "time": STAMP, "status": "given"},
    {"dose": "0.125 mg/hr", "time": STAMP, "status": "given"},
    {"dose": "0.125 mg", "time": STAMP, "status": "held"},
    {"dose": "", "time": STAMP, "status": "unavailable"},
    {"dose": "", "time": "invalid", "status": "held"},
    {"dose": "", "time": "", "status": "unknown"},
    {"dose": "0.125 mg\nPRIVATE_CLINICIAN", "time": STAMP, "status": "given"},
])
def test_invalid_or_unsanitized_saved_administration_is_rejected(value):
    before = deepcopy(value)
    with pytest.raises(ValueError):
        validate_dose_admin(value)
    assert value == before
