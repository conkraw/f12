"""Synthetic medication records for the CBC schedule marker."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from import_review import diagnostic
from lab_review import heparin_infusion_status
from medications import parse_medications, validate_medication


AS_OF = datetime(2026, 1, 2, 17, tzinfo=timezone.utc)


def _heparin_row(name="heparin infusion", dose="12 units/kg/hr", route="Intravenous",
                 frequency="Continuous", rate="", admin="", **display):
    line = "\t".join([name, dose, route, frequency, "", rate, admin])
    parsed = parse_medications("Medications:\n• " + line)
    assert not parsed.error and len(parsed.rows) == 1
    row = parsed.rows[0]
    row.update(display)
    validate_medication(row)
    return row


@pytest.mark.parametrize("options", [
    {}, {"name": "heparin sodium (porcine)"}, {"name": "UFH", "dose": "8 U/kg/hr"},
    {"name": "heparin sodium", "dose": "1,200 units/hr", "route": "IV"},
    {"name": "[START ON 01/01/2026] heparin infusion"},
    {"admin": "Rate change 0.01 units/kg/hr at 01/02/26 1000", "rate": "0 mL/hr"},
])
def test_active_heparin_infusion(options):
    sheet = {"medications": [_heparin_row(**options)]}
    assert heparin_infusion_status(sheet, AS_OF) is True


@pytest.mark.parametrize("options", [
    *[{"name": name} for name in (
        "heparin for line patency", "heparin lock", "heparin line care", "heparin flush",
        "heparin bolus", "heparin KVO", "heparin carrier", "taurolidine-heparin lock",
        "enoxaparin", "sodium chloride with heparin", "[Held by provider] heparin",
        "Discontinued: heparin", "[START ON 01/03/2026] heparin")],
    *[{"admin": event + " at 01/02/26 1000"} for event in (
        "Paused", "Held", "Stopped", "Not given", "Not administered", "Discontinued")],
    {"route": "Subcutaneous"}, {"route": "Intra-arterial"}, {"route": "Intracatheter"},
    {"hidden": True}, {"include": False}, {"section": "Ignore"},
    {"admin": "0.00 units/kg/hr", "rate": "2 mL/hr"}, {"rate": "0 mL/hr"},
    {"frequency": "PRN"}, {"frequency": "Once"}, {"frequency": "Q8h"},
])
def test_no_active_heparin_infusion(options):
    sheet = {"medications": [_heparin_row(**options)]}
    assert heparin_infusion_status(sheet, AS_OF) is False


@pytest.mark.parametrize("options", [
    {"name": "[START ON unknown] heparin"}, {"admin": "unreadable"},
    {"name": "heparin in 0.9% NS", "dose": "2 mL/hr"},
])
def test_uncertain_heparin_infusion(options):
    sheet = {"medications": [_heparin_row(**options)]}
    assert heparin_infusion_status(sheet, AS_OF) is None


def test_heparin_saved_row_without_route():
    # The importer rejects incomplete rows, but saved medication rows may lack a route.
    row = _heparin_row()
    row["route"] = ""
    validate_medication(row)
    assert heparin_infusion_status({"medications": [row]}, AS_OF) is None


def test_heparin_context_and_precedence():
    assert heparin_infusion_status({}, AS_OF) is None
    assert heparin_infusion_status({"medications": []}, AS_OF) is False
    sheet = {"medications": [_heparin_row(admin="unreadable"), _heparin_row()]}
    original = deepcopy(sheet)
    assert heparin_infusion_status(sheet, AS_OF) is True
    assert sheet == original
    sheet["import_warnings"] = {"b": [diagnostic("b", "section_parse_failed")]}
    assert heparin_infusion_status(sheet, AS_OF) is None


def test_line_fluid_and_distinct_held_drip():
    name = "heparin 1 unit/mL in NaCl 0.45% infusion"
    fluid = _heparin_row(name, "2 mL/hr", rate="2 mL/hr")
    held = _heparin_row("[Held by provider] heparin infusion")
    assert heparin_infusion_status({"medications": [fluid, held]}, AS_OF) is False
    for row in (_heparin_row(name), _heparin_row("heparin infusion (no bolus)"),
                _heparin_row(custom_text="heparin drip, no bolus"),
                _heparin_row(name.replace("1 unit/mL", "100 units/mL"), "2 mL/hr")):
        assert heparin_infusion_status({"medications": [fluid, held, row]}, AS_OF) is True
