"""Synthetic order versus administration regressions across handoff outputs."""
from copy import deepcopy
from datetime import datetime, timezone
from html import unescape
from io import BytesIO
import json
import re

import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_pdf, handoff_text
from infusions import infusion_entry
from medication_admin import DOSE_ADMIN_KEY
from medications import format_medication, parse_medications, validate_medication
from models import new_sheet, new_vault, save_sheet_in, validate_sheet
from security import generate_key, open_vault, seal_vault


STAMP = "11/04/26 0915"
NOW = datetime(2026, 11, 4, 16, 0, tzinfo=timezone.utc)


def order(dose="0.024 mg/kg", admin="0.144 mg at " + STAMP, *,
          name="HYDROmorphone 10 mg/50 mL NaCl 0.9 % NCS infusion syringe (neo/ped)",
          frequency="q1h PRN", route="Intravenous", rate=""):
    block = "Medications:\n" + "\t".join(
        [name, dose, route, frequency, "PROVIDER_PRIVATE_SENTINEL", rate, admin]
    )
    parsed = parse_medications(block)
    assert not parsed.error, parsed.issues
    row = parsed.rows[0]
    row["section"] = "Neurologic"
    return row


def sheet_with(row, dosing_weight="", measured_weight=None):
    sheet = new_sheet("P4102")
    sheet["fields"]["Diagnoses"] = "Synthetic administration display example"
    sheet["dosing_weight"] = dosing_weight
    if measured_weight:
        sheet["nutrition"] = {"weight": measured_weight, "z_score": "", "include": True}
    sheet["medications"] = [deepcopy(row)]
    validate_sheet(sheet)
    return sheet


def plain(value):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", value))).strip()


def test_actual_administered_mg_and_ordered_mg_per_kg_do_not_need_a_weight():
    row = order()
    sheet = sheet_with(row)
    before = deepcopy((row, sheet))
    assert not sheet["dosing_weight"] and sheet["nutrition"] is None
    assert row[DOSE_ADMIN_KEY] == {"dose": "0.144 mg", "time": STAMP, "status": "given"}
    assert format_medication(row, sheet) == (
        "HYDROmorphone 0.024 mg/kg ordered | IV | Q1H PRN\n"
        "Last given: 0.144 mg [" + STAMP + "]"
    )
    assert "6 kg" not in format_medication(row, sheet)
    assert (row, sheet) == before


@pytest.mark.parametrize("weight,measured", [("10 kg", None), ("", "12 kg")])
def test_present_weight_does_not_replace_a_recorded_administered_amount(weight, measured):
    row = order()
    sheet = sheet_with(row, weight, measured)
    rendered = format_medication(row, sheet)
    assert "0.024 mg/kg ordered" in rendered
    assert "Last given: 0.144 mg [" + STAMP + "]" in rendered
    assert "Last given: 0.24 mg" not in rendered
    assert "Last given: 0.288 mg" not in rendered
    assert row["dose"] == "0.024 mg/kg"


def test_old_absolute_administration_remains_distinct_from_current_order_and_calculation():
    row = order("2 mg", "1 mg at 10/30/26 0830", name="midazolam injection 2 mg")
    sheet = sheet_with(row, "10 kg")
    before = deepcopy((row, sheet))
    current, last = format_medication(row, sheet).splitlines()
    assert current.startswith("midazolam 2 mg ordered |")
    assert "Calc: 0.2 mg/kg/dose (DCW 10 kg)" in current
    assert last == "Last given: 1 mg [10/30/26 0830]"
    assert "Calc:" not in last and "0.1 mg/kg" not in current
    assert (row, sheet) == before


def test_matching_absolute_amount_is_not_repeated_and_source_admin_is_retained():
    row = order("1 mg", "1.0 mg at " + STAMP, name="midazolam injection 1 mg")
    before = deepcopy(row)
    assert format_medication(row) == "midazolam 1 mg | IV | Q1H PRN"
    assert row[DOSE_ADMIN_KEY]["dose"] == "1.0 mg"
    assert row == before


@pytest.mark.parametrize("admin", ["", "not readable", "0.144 mg", "0.144 mg/hr at " + STAMP])
def test_missing_or_ambiguous_administration_never_becomes_an_invented_absolute_dose(admin):
    row = order(admin=admin)
    for sheet in (sheet_with(row), sheet_with(row, "6 kg")):
        rendered = format_medication(row, sheet)
        assert "0.024 mg/kg ordered" in rendered
        assert rendered.endswith("\nLast given: UNK")
        assert "Last given: 0.144 mg" not in rendered
        assert row[DOSE_ADMIN_KEY]["dose"] == ""


def test_legacy_weight_based_record_is_readable_and_explicit_about_missing_admin():
    row = order()
    row.pop(DOSE_ADMIN_KEY)
    before = deepcopy(row)
    validate_medication(row)
    assert format_medication(row).endswith("\nLast given: UNK")
    assert row == before


@pytest.mark.parametrize("source,label", [
    ("Held", "Held"), ("Not given", "Not given"),
    ("Not administered", "Not administered"), ("Refused", "Refused"),
])
def test_explicit_nongiven_event_is_not_reported_as_an_actual_dose(source, label):
    row = order("2 mg", source + " at " + STAMP, name="midazolam injection 2 mg")
    rendered = format_medication(row)
    assert rendered.startswith("midazolam 2 mg ordered | IV | Q1H PRN")
    assert rendered.endswith("\nLast admin: " + label + " [" + STAMP + "]")
    assert "Last given:" not in rendered
    assert row[DOSE_ADMIN_KEY]["dose"] == ""


def test_custom_wording_remains_authoritative_and_prn_count_stays_with_order():
    row = order()
    row["_prn_count"] = 2
    rendered = format_medication(row)
    assert "Q1H PRN × 2\nLast given:" in rendered
    row["custom_text"] = "Exact custom wording | PRN"
    before = deepcopy(row)
    assert format_medication(row) == "Exact custom wording | PRN × 2"
    assert row == before


@pytest.mark.parametrize("frequency,dose", [
    ("Continuous", "0.1 mg/kg/hr"), ("Titrate", "0.1 mg/kg/hr"),
    ("q1h PRN", "0.1 mg/kg/hr"), ("Continuous PRN", "0.1 mg/kg"),
])
def test_continuous_or_rate_orders_do_not_receive_intermittent_admin_metadata(frequency, dose):
    row = order(dose, "0.1 mg/kg/hr at " + STAMP,
                name="midazolam 50 mg/50 mL infusion", frequency=frequency, rate="1 mL/hr")
    assert DOSE_ADMIN_KEY not in row
    assert "Last given:" not in format_medication(row)
    assert "midazolam 50 mg/50 mL infusion" in format_medication(row)


def test_continuous_infusion_preserves_exact_concentration_rates_and_timestamp():
    row = order("0.1 mg/kg/hr", "0.08 mg/kg/hr at " + STAMP,
                name="midazolam 50 mg/50 mL infusion", frequency="Continuous", rate="1 mL/hr")
    before = deepcopy(row)
    assert infusion_entry(row) == (
        "midazolam 50 mg/50 mL infusion\n"
        "Last Admin rate: 0.08 mg/kg/hr [" + STAMP + "]\n"
        "Recorded rate: 1 mL/hr\nIntravenous | Continuous"
    )
    assert row == before


def test_explicit_infusion_override_does_not_show_saved_intermittent_metadata():
    row = order()
    row["infusion_mode"] = "infusion"
    assert "Last given:" not in format_medication(row)
    assert "Last given:" not in infusion_entry(row)


def test_import_sanitizes_source_and_archive_retains_only_recorded_dose_metadata():
    row = order()
    assert "PROVIDER_PRIVATE_SENTINEL" not in json.dumps(row)
    assert set(row[DOSE_ADMIN_KEY]) == {"dose", "time", "status"}
    sheet = sheet_with(row)
    vault = save_sheet_in(new_vault(), sheet)
    key = generate_key()
    sealed = seal_vault(vault, key)
    restored = open_vault(sealed, key)
    assert restored["rooms"]["P4102"]["medications"][0][DOSE_ADMIN_KEY] == row[DOSE_ADMIN_KEY]
    assert "Last given: 0.144 mg" in handoff_text(restored["rooms"]["P4102"], NOW)
    invalid = order(admin="0.144 mg by PRIVATE_ADMIN_SENTINEL at " + STAMP)
    assert "PRIVATE_ADMIN_SENTINEL" not in json.dumps(invalid)
    assert invalid[DOSE_ADMIN_KEY]["status"] == "unreadable"


@pytest.mark.parametrize("kind", ["text", "html", "pdf"])
def test_given_and_ordered_values_reach_exports_without_changing_source(kind):
    sheet = sheet_with(order())
    before = deepcopy(sheet)
    if kind == "text":
        output = handoff_text(sheet, NOW)
    elif kind == "html":
        output = handoff_html(sheet, NOW)
    else:
        output = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(handoff_pdf(sheet, NOW))).pages)
    rendered = plain(output)
    assert "HYDROmorphone 0.024 mg/kg ordered | IV | Q1H PRN" in rendered
    assert "Last given: 0.144 mg [" + STAMP + "]" in rendered
    assert "10 mg/50 mL" not in rendered
    assert "PROVIDER_PRIVATE_SENTINEL" not in rendered
    assert sheet == before
