"""Synthetic checks for system-specific order text and stable lab ordering."""
from copy import deepcopy
import random

import pytest

from active_orders import (active_orders_text, lab_schedule_text, neuro_care_text,
                           respiratory_imaging_text)


def row(name, frequency="Daily", duration="Until Specified", category="lab"):
    return {"category": category, "name": name,
            "frequency": frequency, "duration": duration}


def snapshot(*rows, capd=False, therapy=None):
    data = {"schema": 1, "rows": list(rows), "capd_ordered": capd}
    if therapy is not None:
        data["therapy_orders"] = therapy
    return data


def test_lab_order_is_consistent_when_source_report_order_changes():
    data = snapshot(
        row("Zeta assay"), row("Blood culture"), row("Digoxin Level"),
        row("POC CG8 ARTERIAL BY ISTAT"), row("HEPARIN LOW MOLECULAR WEIGHT"),
        row("Potassium"), row("Hepatic function panel"), row("Phosphorus"),
        row("Magnesium"), row("Comprehensive Metabolic Panel"),
        row("Basic Metabolic Panel"), row("CBC and differential"),
        row("ALPHA assay"), row("XR chest 1 view", category="imaging"),
        capd=True, therapy=["PT", "OT"],
    )
    expected = ("CBC QD, BMP QD, CMP QD, Mg QD, Phos QD, Hepatic function panel QD, "
                "K QD, Xa Level QD, ABG/CG8 QD, Digoxin QD, Blood cx QD, "
                "ALPHA assay QD, Zeta assay QD")
    for seed in range(4):
        random.Random(seed).shuffle(data["rows"])
        original = deepcopy(data)
        assert lab_schedule_text(data) == expected
        assert data == original


@pytest.mark.parametrize("liver_name", [
    "LFTs", "Hepatic function panel", "Liver function panel", "Liver panel",
])
def test_liver_panel_aliases_follow_phosphorus_without_rewriting_the_name(liver_name):
    data = snapshot(row(liver_name), row("Phosphorus"), row("Magnesium"), row("K"))
    assert lab_schedule_text(data) == "Mg QD, Phos QD, " + liver_name + " QD, K QD"


def test_abbreviations_sort_without_case_sensitivity_and_coagulation_stays_in_labs():
    data = snapshot(row("PT/INR"), row("lFtS"), row("pHoS"), row("mG"),
                    row("cMp"), row("bMp"), row("cBc"), therapy=["PT", "OT"])
    assert lab_schedule_text(data) == (
        "CBC QD, bMp QD, cMp QD, mG QD, pHoS QD, lFtS QD, PT/INR QD")
    assert neuro_care_text({"active_orders": data}) == "PT/OT"


def test_only_exact_duplicates_collapse_and_distinct_schedules_survive():
    data = snapshot(
        row("CBC", "Daily"), row("CBC", "q12h", "3 Days"),
        row("CBC", "q12h", "2 Occurrences"), row("CBC", "q12h", "3 Days"),
        row("CBC auto differential", "Once", "1 Occurrences"),
        row("Unfamiliar assay (Research ONLY)", "at dialysis", "2 Weeks"),
    )
    text = lab_schedule_text(data)
    assert text.count("CBC ") == 4
    assert "CBC QD" in text
    assert "CBC Q12 x 3 days" in text
    assert "CBC Q12 x 2 draws" in text
    assert "CBC x1" in text
    assert text.endswith("Unfamiliar assay (Research ONLY) at dialysis x 2 weeks")
    data["rows"].reverse()
    assert lab_schedule_text(data) == text


@pytest.mark.parametrize("therapy,capd,expected", [
    (None, False, ""), ([], False, ""), (["PT"], False, "PT"),
    (["OT"], False, "OT"), (["PT", "OT"], False, "PT/OT"),
    (None, True, "CAPD screening"),
    (["PT", "OT"], True, "PT/OT, CAPD screening"),
])
def test_neuro_care_uses_only_explicit_saved_order_flags(therapy, capd, expected):
    data = snapshot(row("CBC"), capd=capd, therapy=therapy)
    sheet = {"active_orders": data, "fields": {"Neurologic": "CAPD: 7"}}
    original = deepcopy(sheet)
    assert neuro_care_text(sheet) == expected
    assert lab_schedule_text(data) == "CBC QD"
    assert sheet == original


def test_resp_imaging_keeps_only_cxr_and_preserves_schedules_and_views():
    data = snapshot(
        row("XR chest 1 view", "Daily", "3 Occurrences", "imaging"),
        row("XR chest 1 view", "Daily", "3 Occurrences", "imaging"),
        row("XR chest 2 views", "Once", "1 Occurrences", "imaging"),
        row("XR chest portable", "q6h PRN", "Until Specified", "imaging"),
        row("CT chest with contrast", category="imaging"),
        row("XR abdomen 1 view", category="imaging"),
        row("ECG 12 lead", category="imaging"),
        row("Pediatric Transthoracic Echo (TTE)", category="imaging"),
        row("CBC"), capd=True, therapy=["PT"],
    )
    sheet = {"active_orders": data}
    original = deepcopy(sheet)
    assert respiratory_imaging_text(sheet) == "CXR QD x 3 studies, CXR 2V x1, CXR Q6 PRN"
    assert lab_schedule_text(data) == "CBC QD"
    assert sheet == original


@pytest.mark.parametrize("sheet", [
    None, {}, {"active_orders": None}, {"active_orders": {}},
    {"active_orders": snapshot(capd=True, therapy=["PT"]), "import_warnings": {"ah": []}},
    {"active_orders": snapshot(capd=True, therapy=["PT"]), "import_warnings": "invalid"},
    {"active_orders": snapshot(capd=True, therapy=["PT"]), "import_warnings": []},
    {"active_orders": {"schema": 1, "rows": [], "capd_ordered": "yes"}},
    {"active_orders": snapshot(capd=True, therapy=["PT", "SLP"])},
])
def test_system_order_lines_hide_missing_or_invalid_active_order_source(sheet):
    assert neuro_care_text(sheet) == ""
    assert respiratory_imaging_text(sheet) == ""


def test_unrelated_section_warning_does_not_hide_order_evidence():
    sheet = {"active_orders": snapshot(row("XR chest 1 view", category="imaging"),
                                       capd=True, therapy=["OT"]),
             "import_warnings": {"y": ["unreadable score"]}}
    assert neuro_care_text(sheet) == "OT, CAPD screening"
    assert respiratory_imaging_text(sheet) == "CXR QD"


def test_empty_lab_schedule_and_legacy_internal_inventory():
    assert lab_schedule_text(None) == ""
    data = snapshot(row("XR chest 1 view", category="imaging"),
                    capd=True, therapy=["PT", "OT"])
    assert lab_schedule_text(data) == ""
    assert active_orders_text(data) == "CXR QD, PT/OT, CAPD screening"


def test_malformed_lab_snapshot_is_rejected_instead_of_partially_displayed():
    with pytest.raises(ValueError):
        lab_schedule_text(snapshot({"category": "lab", "name": "CBC"}))
