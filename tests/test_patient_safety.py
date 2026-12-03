"""Synthetic current-device safety checks, without inferring from other data."""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from devices import parse_devices
from lab_windows import EASTERN, display_clock
from patient_safety import patient_safety_rows


NOW = datetime(2026, 12, 3, 14, 0, tzinfo=EASTERN)


def device(kind="CVC", label="CVC Right internal jugular", date="11/24/2026", **overrides):
    return {
        "id": uuid4().hex, "kind": kind, "label": label, "date": date,
        "size": "", "secured": "", "status": "", "removed": False,
        "include": True, **overrides,
    }


def sheet(room="P4102", u=(), v=(), warnings=None):
    return {
        "room": room, "devices": {"rows": list(u)} if u else None,
        "neuro_devices": {"rows": list(v)} if v else None,
        "import_warnings": warnings or {},
    }


@pytest.mark.parametrize("date,days,alert", [
    ("12/03/2026", 1, ""),
    ("11/25/2026", 9, ""),
    ("11/24/2026", 10, "!"),
    ("11/23/2026", 11, "!"),
    ("11/24/26", 10, "!"),
    ("", None, ""),
    ("12/04/2026", None, ""),
    ("02/30/2026", None, ""),
    ("unknown", None, ""),
])
def test_cvc_days_and_day_ten_threshold(date, days, alert):
    result = patient_safety_rows([sheet(u=[device(date=date)])], NOW)
    assert result["cvc"] == [{"Room": "P4102", "Line": "CVC Right internal jugular", "Days": days, "Alert": alert}]
    assert result["foley"] == result["unavailable_rooms"] == []


def test_days_use_eastern_calendar_including_insertion_day_one():
    rows = [sheet(u=[device(date="12/03/2026")])]
    assert patient_safety_rows(rows, datetime(2026, 12, 4, 4, 59, tzinfo=timezone.utc))["cvc"][0]["Days"] == 1
    assert patient_safety_rows(rows, datetime(2026, 12, 4, 5, 0, tzinfo=timezone.utc))["cvc"][0]["Days"] == 2
    with display_clock(NOW):
        assert patient_safety_rows(rows)["cvc"][0]["Days"] == 1


@pytest.mark.parametrize("kind,label", [
    ("CVC", "CVC Left femoral"),
    ("PICC", "PICC Right arm"),
    ("Other", "CVL Left femoral"),
    ("Other", "Central venous catheter Left femoral"),
    ("Other", "PICC Left arm"),
])
def test_central_access_includes_picc_and_legacy_cvl(kind, label):
    assert patient_safety_rows([sheet(u=[device(kind, label)])], NOW)["cvc"] == [
        {"Room": "P4102", "Line": label, "Days": 10, "Alert": "!"},
    ]


@pytest.mark.parametrize("kind,label", [
    ("PIV", "PIV Right hand"),
    ("Arterial line", "Arterial line Left radial"),
    ("Other", "Peripheral IV Right hand"),
    ("Other", "Arterial catheter Left radial"),
    ("EVD", "Ventricular drainage catheter"),
])
def test_other_access_and_drains_are_not_central_lines(kind, label):
    assert patient_safety_rows([sheet(u=[device(kind, label)])], NOW)["cvc"] == []


@pytest.mark.parametrize("kind,label", [
    ("Urinary catheter", "Urinary catheter Non-latex 6 Fr"),
    ("Urinary catheter", "Urethral Catheter 8 Fr"),
    ("Urinary catheter", "Foley 8 Fr"),
    ("Other", "Foley 8 Fr"),
    ("Other", "Indwelling urethral catheter 8 Fr"),
    ("Urinary catheter", "Urinary catheter Straight-tip 8 Fr"),
    ("Urinary catheter", "Urinary catheter Straight tip 8 Fr"),
    ("Urinary catheter", "Urinary catheter Straight  tip 8 Fr"),
])
def test_explicit_foley_or_urethral_device_records_are_included(kind, label):
    result = patient_safety_rows([sheet(u=[device(kind, label)])], NOW)
    assert result["foley"] == [{"Room": "P4102"}]
    assert result["cvc"] == []


@pytest.mark.parametrize("label", [
    "Suprapubic catheter 8 Fr", "Foley suprapubic 8 Fr", "Supra-pubic catheter",
    "External urinary catheter", "Urinary catheter External", "Condom catheter",
    "Urinary catheter Intermittent", "Straight catheter", "Urinary catheter (straight)",
    "Urinary catheter in-and-out", "Foley in and out", "Urinary catheter in/out", "Urinary catheter in / out",
])
def test_foley_list_excludes_explicit_non_foley_devices(label):
    assert patient_safety_rows([sheet(u=[device("Urinary catheter", label)])], NOW)["foley"] == []


def test_foley_used_for_another_device_type_is_not_a_urinary_catheter():
    assert patient_safety_rows([sheet(u=[device("Feeding tube", "Gastrostomy Foley catheter")])], NOW)["foley"] == []


@pytest.mark.parametrize("label", [
    "No Foley catheter", "History of Foley catheter", "Plan for urinary catheter",
    "No indwelling urethral catheter",
])
def test_legacy_other_rows_require_a_named_urinary_device_at_the_start(label):
    assert patient_safety_rows([sheet(u=[device("Other", label)])], NOW)["foley"] == []


def test_excluded_removed_and_hidden_devices_do_not_count():
    rows = [
        device(include=False), device(label="CVC Left femoral", removed=True),
        device("Urinary catheter", "Foley", include=False),
        device("Urinary catheter", "Urethral catheter", removed=True),
    ]
    result = patient_safety_rows([sheet(u=rows)], NOW)
    assert result == {"foley": [], "cvc": [], "unavailable_rooms": []}
    hidden = sheet(u=[device(), device("Urinary catheter", "Foley")],
                   warnings={"u": [{"action": "devices_hidden"}]})
    assert patient_safety_rows([hidden], NOW) == {"foley": [], "cvc": [], "unavailable_rooms": ["P4102"]}


def test_both_device_sections_work_and_partial_failure_retains_the_other_section():
    hidden = sheet(
        u=[device(label="CVC Hidden")],
        v=[device(label="CVC Visible"), device("Urinary catheter", "Foley")],
        warnings={"u": [{"action": "devices_hidden"}]},
    )
    result = patient_safety_rows([hidden], NOW)
    assert result["unavailable_rooms"] == ["P4102"]
    assert result["foley"] == [{"Room": "P4102"}]
    assert [row["Line"] for row in result["cvc"]] == ["CVC Visible"]
    hidden["import_warnings"] = {"v": [{"action": "neuro_devices_hidden"}]}
    result = patient_safety_rows([hidden], NOW)
    assert result["unavailable_rooms"] == ["P4102"] and result["foley"] == []
    assert [row["Line"] for row in result["cvc"]] == ["CVC Hidden"]


def test_nonhidden_review_items_do_not_make_valid_device_data_unavailable():
    row = sheet(u=[device()], warnings={"u": [{"action": "field_unknown"}], "a": [{"action": "not_updated"}]})
    result = patient_safety_rows([row], NOW)
    assert len(result["cvc"]) == 1 and result["unavailable_rooms"] == []


def test_matching_u_v_identity_deduplicates_but_different_lines_are_retained():
    a = device(label="CVC Right IJ", date="11/24/26", size="5 Fr", secured="12 cm")
    duplicate = device("Other", "CVL right  IJ", date="11/24/2026", size="5 Fr", secured="12 cm", status="Patent")
    distinct = [
        device(label="CVC Left IJ", size="5 Fr", secured="12 cm"),
        device(label="CVC Right IJ", date="11/23/2026", size="5 Fr", secured="12 cm"),
        device(label="CVC Right IJ", size="7 Fr", secured="12 cm"),
        device(label="CVC Right IJ", size="5 Fr", secured="15 cm"),
    ]
    handoff = sheet(u=[a] + distinct, v=[duplicate])
    before = deepcopy(handoff)
    result = patient_safety_rows([handoff], NOW)
    assert len(result["cvc"]) == 5
    assert [row["Days"] for row in result["cvc"]] == [10, 10, 11, 10, 10]
    assert handoff == before


def test_rooms_sort_naturally_and_foley_rooms_are_unique():
    handoffs = [
        sheet("P410", u=[device(), device("Urinary catheter", "Foley")]),
        sheet("P42", v=[device(), device("Urinary catheter", "Foley"), device("Urinary catheter", "Urethral catheter")]),
        sheet("P43", warnings={"u": [{"action": "devices_hidden"}], "v": [{"action": "neuro_devices_hidden"}]}),
        sheet("P41", warnings={"v": [{"action": "neuro_devices_hidden"}]}),
    ]
    before = deepcopy(handoffs)
    result = patient_safety_rows(handoffs, NOW)
    assert result["foley"] == [{"Room": "P42"}, {"Room": "P410"}]
    assert [row["Room"] for row in result["cvc"]] == ["P42", "P410"]
    assert result["unavailable_rooms"] == ["P41", "P43"]
    assert handoffs == before


def test_no_device_is_inferred_from_other_handoff_sections():
    handoff = sheet()
    handoff.update({"fields": {"Diagnoses": "Foley catheter and central line", "Cardiovascular": "CVC care"},
                    "medications": [{"name": "Foley and central line medications"}],
                    "active_orders": {"notes": "Insert Foley and CVC"}})
    assert patient_safety_rows([handoff], NOW) == {"foley": [], "cvc": [], "unavailable_rooms": []}
    assert patient_safety_rows([], NOW) == {"foley": [], "cvc": [], "unavailable_rooms": []}


def test_parser_output_and_removed_inventory_work_without_modification():
    parsed = parse_devices(
        "CVC 11/24/26 Right Femoral-Site Assessment: Clean\n"
        "PICC 11/25/26 Left Arm-Site Assessment: Clean\n"
        "Urethral Catheter Straight-tip 8 Fr-Site Assessment: Clean\n"
        "[REMOVED] CVC 11/20/26 Left Femoral-Site Assessment: Clean\n"
        "Suprapubic Catheter 8 Fr-Site Assessment: Clean"
    )
    assert not parsed.error
    handoff = sheet()
    handoff["devices"] = parsed.data
    before = deepcopy(handoff)
    result = patient_safety_rows([handoff], NOW)
    assert result["foley"] == [{"Room": "P4102"}]
    assert [(row["Line"], row["Days"], row["Alert"]) for row in result["cvc"]] == [
        ("CVC Right Femoral", 10, "!"), ("PICC Left Arm", 9, ""),
    ]
    assert handoff == before
