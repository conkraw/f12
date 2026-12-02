"""Synthetic therapy-order evidence and shared handoff schedule integration."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from active_orders import (active_orders_text, capd_order_status,
                           mechanical_prophylaxis_text, parse_active_orders,
                           validate_active_orders)
from batching import available_handoffs
from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement, import_sections
from lab_windows import EASTERN
from models import SCHEDULE_TITLE, fields_with_medications, new_sheet, new_vault, save_sheet_in
from security import generate_key, open_vault, seal_vault


NOW = datetime(2026, 12, 1, 16, 30, tzinfo=EASTERN)


def order(name, frequency="Until therapy completed", occurrences="1 Occurrences", extra=""):
    return ("\t" + name + "\n\t\tFrequency: " + frequency
            + "\n\t\tNumber of Occurrences: " + occurrences + "\n" + extra)


def source(*kinds):
    return "Active Orders\n" + "".join(kind + "\n" + order(kind + " eval and treat") for kind in kinds)


def block(text):
    return "ah" * 12 + "\n" + text + "ah" * 12


def parsed(text):
    result = parse_active_orders(text)
    assert not result.error
    assert result.data is not None
    return result.data


def imported(text):
    result = import_replacement("P4102", block(text), new_vault()["settings"])
    assert not result.errors and result.sheet is not None
    return result.sheet


@pytest.mark.parametrize("kinds,label", [
    (("PT",), "PT"), (("OT",), "OT"), (("PT", "OT"), "PT/OT"),
    (("OT", "PT"), "PT/OT"), (("PT", "PT", "OT", "OT"), "PT/OT"),
])
def test_therapy_orders_render_once_without_invented_visit_frequency(kinds, label):
    data = parsed(source(*kinds))
    assert data["therapy_orders"] == label.split("/")
    assert active_orders_text(data) == label
    assert data["rows"] == []
    assert "Until therapy completed" not in repr(data)


@pytest.mark.parametrize("category,name,expected", [
    ("PT", "PT evaluate and treat", "PT"),
    ("PT", "Physical Therapy evaluation and treatment", "PT"),
    ("Physical Therapy", "Referral to physical therapy", "PT"),
    ("OT", "OT evaluation", "OT"),
    ("OT", "Occupational therapy consult", "OT"),
    ("Occupational Therapy", "Inpatient consult to Occupational Therapy", "OT"),
    ("ot", "ot   eval & treat", "OT"),
])
def test_positive_therapy_title_variants_in_matching_categories(category, name, expected):
    data = parsed("Active Orders\n" + category + "\n" + order(name))
    assert active_orders_text(data) == expected


@pytest.mark.parametrize("category,name", [
    ("Medications", "PT eval and treat"), ("Nursing", "OT eval and treat"),
    ("PT", "OT eval and treat"), ("OT", "PT eval and treat"),
    ("PT", "PT precautions"), ("OT", "OT screening"),
    ("PT", "Do not order PT eval and treat"), ("OT", "OT eval and treat not indicated"),
    ("OT", "OT evaluation documentation"), ("PT", "PT evaluation refused"),
])
def test_comments_wrong_categories_and_non_orders_do_not_set_therapy_flags(category, name):
    data = parsed("Active Orders\n" + category + "\n" + order(name,
                  extra="\t\tOrder Comments: PT eval and treat\n\t\tOT eval and treat\n"))
    assert "therapy_orders" not in data
    assert active_orders_text(data) == ""


@pytest.mark.parametrize("category,name,extra", [
    ("PT", "PT eval and treat", "\t\tStatus: Discontinued\n"),
    ("OT", "OT eval and treat", "\t\tOrder Status: Held by provider\n"),
    ("PT", "PT eval and treat (Completed)", ""),
    ("OT", "OT eval and treat (Held)", ""),
])
def test_inactive_or_held_therapy_source_is_rejected(category, name, extra):
    result = parse_active_orders("Active Orders\n" + category + "\n" + order(name, extra=extra))
    assert result.error and result.data is None


@pytest.mark.parametrize("entry", [
    "\tPT eval and treat\n",
    "\tPT eval and treat\n\t\tFrequency: Until therapy completed\n",
    "PT eval and treat\n\t\tFrequency: Until therapy completed\n",
    order("PT eval and treat") + "\t\tUNRECOGNIZED_FIELDS\n",
])
def test_incomplete_or_damaged_therapy_order_is_rejected(entry):
    result = parse_active_orders("Active Orders\nPT\n" + entry)
    assert result.error and result.data is None


@pytest.mark.parametrize("flags", [None, "PT/OT", True, ["OT", "PT"], ["PT", "PT"], ["SLP"], [[]]])
def test_invalid_therapy_snapshot_is_rejected(flags):
    with pytest.raises(ValueError):
        validate_active_orders({"schema": 1, "rows": [], "capd_ordered": False, "therapy_orders": flags})


def combined_source():
    return (source("OT", "PT")
            + "Imaging\n" + order("XR chest 1 view", "Daily", "7 Days")
            + order("CT head without contrast", "Once")
            + "ECG\n" + order("ECG 12 lead", "Daily")
            + "Echocardiography\n" + order("Pediatric Transthoracic Echo (TTE)", "Once")
            + "Lab\n" + order("HEPARIN LOW MOLECULAR WEIGHT", "q24h", "Until Specified")
            + "Nursing\n" + order("Cornell Assessment of Pediatric Delirium", "Until discontinued", "Until Specified")
            + order("Apply sequential compression device", "Until discontinued", "Until Specified"))


@pytest.mark.parametrize("renderer", [handoff_text, handoff_html, handoff_pdf])
def test_system_orders_keep_cxr_xa_and_scd_rules_without_schedule_duplicates(renderer):
    patient = imported(combined_source())
    before = deepcopy(patient)
    expected = "CXR QD x 7 days, Xa Level Q24, PT/OT, CAPD screening"
    assert active_orders_text(patient["active_orders"]) == expected
    rendered = renderer(patient, NOW)
    if isinstance(rendered, bytes):
        rendered = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(rendered)).pages)
    rendered = " ".join(rendered.split())
    for label in ("Neuro Care:", "Imaging:", "CXR QD x 7 days", "Xa Level Q24", "PT/OT, CAPD screening"):
        assert label in rendered
    assert expected not in rendered
    assert rendered.count("PT/OT") == rendered.count("CAPD screening") == 1
    assert rendered.count("CXR QD x 7 days") == 1
    assert fields_with_medications(patient)[SCHEDULE_TITLE] == "Xa Level Q24"
    assert "ECG QD" not in rendered and "Echo x1" not in rendered and "CT head" not in rendered
    assert mechanical_prophylaxis_text(patient) == "SCD"
    assert capd_order_status(patient) is True
    assert patient == before


def test_reimport_replaces_therapy_flags_and_rejected_ah_cannot_show_prior_orders():
    patient = imported(source("PT", "OT"))
    refreshed = import_sections(patient, block(source("OT")), new_vault()["settings"])
    assert not refreshed.errors
    assert active_orders_text(refreshed.sheet["active_orders"]) == "OT"
    cleared = import_sections(refreshed.sheet, block(source()), new_vault()["settings"])
    assert not cleared.errors
    assert active_orders_text(cleared.sheet["active_orders"]) == ""
    damaged = import_sections(patient, block("Active Orders\nPT\n\tPT eval and treat\n"), new_vault()["settings"])
    assert damaged.sheet["active_orders"] is None
    assert "PT/OT" not in fields_with_medications(damaged.sheet)[SCHEDULE_TITLE]


def test_legacy_and_current_snapshots_roundtrip_and_therapy_only_handoff_is_printable():
    current = imported(source("PT", "OT"))
    assert list(available_handoffs(new_vault(), {current["room"]: current})) == ["P4102"]
    old = new_sheet("P4104")
    old["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": False}
    vault = save_sheet_in(save_sheet_in(new_vault(), current), old)
    key = generate_key()
    restored = open_vault(seal_vault(vault, key), key)
    assert restored == vault
    assert active_orders_text(restored["rooms"]["P4102"]["active_orders"]) == "PT/OT"
    assert active_orders_text(restored["rooms"]["P4104"]["active_orders"]) == ""
