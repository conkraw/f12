"""Recorded intermittent doses remain distinct from orders. Synthetic data only."""
from copy import deepcopy
from datetime import datetime, timezone
from html import unescape
from io import BytesIO
import json
import re

import pytest
from pypdf import PdfReader

from categories import apply_category_rules
from exports import handoff_html, handoff_pdf, handoff_text, pdf_content_signature
from importing import import_sections
from infusions import infusion_entry
from medications import format_medication, parse_medications, remap, upsert_rule, validate_medication
from models import apply_medications, new_sheet, new_vault, save_sheet_in
from security import generate_key, open_vault, seal_vault
from test_callbacks import app, open_room


STAMP = "12/05/26 0900"
NOW = datetime(2026, 12, 5, 17, 0, tzinfo=timezone.utc)
NAME = "HYDROmorphone 10 mg/50 mL NaCl 0.9 % NCS infusion syringe (neo/ped)"


def source(name=NAME, dose="0.024 mg/kg", route="Intravenous", frequency="q1h PRN",
           admin="0.144 mg at " + STAMP):
    return "Medications:\n" + "\t".join((
        name, dose, route, frequency, "PRIVATE_PROVIDER_SENTINEL", "", admin,
    ))


def order(**kwargs):
    result = parse_medications(source(**kwargs))
    assert not result.error, result.issues
    row = result.rows[0]
    row["section"] = "Neurologic"
    return row


def sheet_with(row):
    sheet = new_sheet("P4102")
    sheet["medications"] = [deepcopy(row)]
    assert not sheet["dosing_weight"]
    assert sheet["nutrition"] is None
    return sheet


def import_block(body):
    return "bbbbbbbb\n" + body + "\nbbbbbbbb"


def visible_text(value):
    value = re.sub(r"<style.*?</style>|<script.*?</script>", "", value, flags=re.S | re.I)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", "", value))).strip()


@pytest.mark.parametrize("kind", ["text", "html", "pdf"])
def test_given_absolute_dose_and_ordered_weight_based_dose_reach_exports_without_weight(kind):
    row = order()
    sheet = sheet_with(row)
    before = deepcopy(sheet)
    assert row["dose_admin"] == {"dose": "0.144 mg", "time": STAMP, "status": "given"}
    if kind == "text":
        output = handoff_text(sheet, NOW)
    elif kind == "html":
        output = handoff_html(sheet, NOW)
    else:
        output = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(handoff_pdf(sheet, NOW))).pages)
    text = visible_text(output)
    assert "0.024 mg/kg ordered" in text
    assert "Last given: 0.144 mg [" + STAMP + "]" in text
    assert "IV | Q1H PRN" in text
    assert "Calc:" not in text
    assert "10 mg/50 mL" not in text
    assert "PRIVATE_PROVIDER_SENTINEL" not in json.dumps(row)
    assert sheet == before


@pytest.mark.parametrize("admin", ["", "PRIVATE_ADMIN_SENTINEL", "0.1 mg/kg/hr at " + STAMP])
def test_missing_or_unusable_given_amount_remains_unknown_for_weight_based_order(admin):
    row = order(admin=admin)
    text = format_medication(row)
    assert "0.024 mg/kg ordered" in text
    assert "Last given: UNK" in text
    assert "0.144 mg" not in text
    assert "PRIVATE_ADMIN_SENTINEL" not in json.dumps(row)


def test_older_rows_without_admin_metadata_remain_valid_and_do_not_invent_given_amount():
    row = order()
    row.pop("dose_admin", None)
    before = deepcopy(row)
    validate_medication(row)
    text = format_medication(row)
    assert "0.024 mg/kg ordered" in text
    assert "Last given: UNK" in text
    assert row == before


def test_different_absolute_order_and_given_amount_are_distinct():
    row = order(dose="1 mg", admin="0.5 mg at " + STAMP)
    text = format_medication(row)
    assert "1 mg" in text.splitlines()[0]
    assert "Last given: 0.5 mg [" + STAMP + "]" in text
    assert row["dose"] == "1 mg"
    assert row["dose_admin"]["dose"] == "0.5 mg"
    assert "0.05 mg/kg" not in text


def test_matching_absolute_dose_keeps_compact_display_and_retains_evidence():
    row = order(dose="0.5 mg", admin="0.5 mg at " + STAMP)
    text = format_medication(row)
    assert "0.5 mg" in text
    assert "Last given" not in text
    assert row["dose_admin"] == {"dose": "0.5 mg", "time": STAMP, "status": "given"}


@pytest.mark.parametrize("dose", ["40 mg/kg/day", "40 mg/kg/24h"])
@pytest.mark.parametrize("frequency", ["q8h", "Continuous"])
def test_daily_total_orders_keep_scheduled_administration_separate_and_infusions_unchanged(dose, frequency):
    row = order(dose=dose, frequency=frequency, admin="80 mg at " + STAMP)
    before = deepcopy(row)
    if frequency == "q8h":
        text = format_medication(row)
        assert dose + " ordered" in text.splitlines()[0]
        assert text.splitlines()[1] == "Last given: 80 mg [" + STAMP + "]"
        assert row["dose_admin"] == {"dose": "80 mg", "time": STAMP, "status": "given"}
        assert "Calc:" not in text
    else:
        assert "dose_admin" not in row
        assert "Last given" not in format_medication(row)
        assert infusion_entry(row) == NAME + "\nDose: " + dose + "\nIntravenous | Continuous"
    assert row["dose"] == dose
    assert row == before


@pytest.mark.parametrize("admin,label", [("Held", "Held"), ("Not given", "Not given"), ("Refused", "Refused")])
def test_nongiven_event_never_reuses_a_given_amount(admin, label):
    row = order(admin=admin + " at " + STAMP)
    text = format_medication(row)
    assert label.casefold() in text.casefold()
    assert "0.144 mg" not in text
    assert row["dose"] == "0.024 mg/kg"
    assert not row["dose_admin"]["dose"]


def test_successful_reimport_replaces_admin_evidence_instead_of_merging_old_dose():
    settings = new_vault()["settings"]
    original = import_sections(new_sheet("P4102"), import_block(source()), settings)
    assert not original.errors, original.errors
    assert original.sheet["medications"][0]["dose_admin"]["dose"] == "0.144 mg"
    revised = import_sections(original.sheet, import_block(source(admin="")), settings)
    assert not revised.errors, revised.errors
    current = revised.sheet["medications"][0]
    assert current["dose_admin"]["status"] == "unavailable"
    assert not current["dose_admin"]["dose"]
    assert "0.144 mg" not in format_medication(current)
    assert original.sheet["medications"][0]["dose_admin"]["dose"] == "0.144 mg"


def test_mapping_and_encrypted_round_trip_preserve_sanitized_evidence():
    row = order()
    evidence = deepcopy(row["dose_admin"])
    settings = new_vault()["settings"]
    rules = upsert_rule([], "hydromorphone", "Neurologic")
    mapped = apply_category_rules(remap([row], rules), settings)
    assert mapped[0]["dose_admin"] == evidence
    sheet = apply_medications(new_sheet("P4102"), mapped)
    vault = save_sheet_in(new_vault(), sheet)
    key = generate_key()
    loaded = open_vault(seal_vault(vault, key), key)
    assert loaded == vault
    assert loaded["rooms"]["P4102"]["medications"][0]["dose_admin"] == evidence
    assert "PRIVATE_PROVIDER_SENTINEL" not in json.dumps(loaded)


@pytest.mark.parametrize("change,value", [("dose", "0.18 mg"), ("time", "12/05/26 1000")])
def test_pdf_signature_changes_when_given_amount_or_time_changes(change, value):
    first = sheet_with(order())
    changed = deepcopy(first)
    changed["medications"][0]["dose_admin"][change] = value
    assert pdf_content_signature(first, NOW) != pdf_content_signature(changed, NOW)


def editor_order(app):
    open_room(app)
    row = order()
    app.st.session_state["drafts"]["P4102"]["medications"] = [row]
    return row


@pytest.mark.parametrize("field,value", [
    ("name", "morphine injection"), ("dose", "0.03 mg/kg"),
    ("route", "Oral"), ("frequency", "q2h PRN"),
])
@pytest.mark.parametrize("path", ["callback", "snapshot"])
def test_actual_source_order_edits_clear_stale_admin_evidence(app, field, value, path):
    row = editor_order(app)
    key = "med_draft_" + row["id"] + "_" + field
    app.st.session_state[key] = value
    if path == "callback":
        app.medication_row_change("P4102", row["id"], field, key)
        revised = app.st.session_state["drafts"]["P4102"]["medications"][0]
    else:
        revised = app.editor_snapshot("P4102")["medications"][0]
        assert row["dose_admin"]["status"] == "given"
    assert revised[field] == value
    assert "dose_admin" not in revised


@pytest.mark.parametrize("path", ["callback", "snapshot"])
def test_unchanged_order_widgets_retain_imported_admin_evidence(app, path):
    row = editor_order(app)
    before = deepcopy(row["dose_admin"])
    for field in ("name", "dose", "route", "frequency"):
        key = "med_draft_" + row["id"] + "_" + field
        app.st.session_state[key] = row[field]
        if path == "callback":
            app.medication_row_change("P4102", row["id"], field, key)
    if path == "callback":
        revised = app.st.session_state["drafts"]["P4102"]["medications"][0]
    else:
        revised = app.editor_snapshot("P4102")["medications"][0]
    assert revised["dose_admin"] == before


@pytest.mark.parametrize("field,value", [("custom_text", "Keep custom wording"), ("include", False)])
@pytest.mark.parametrize("path", ["callback", "snapshot"])
def test_unrelated_display_edits_preserve_admin_evidence(app, field, value, path):
    row = editor_order(app)
    before = deepcopy(row["dose_admin"])
    key = "med_draft_" + row["id"] + "_" + field
    app.st.session_state[key] = value
    if path == "callback":
        app.medication_row_change("P4102", row["id"], field, key)
        revised = app.st.session_state["drafts"]["P4102"]["medications"][0]
    else:
        revised = app.editor_snapshot("P4102")["medications"][0]
    assert revised[field] == value
    assert revised["dose_admin"] == before


def test_continuous_order_keeps_existing_admin_rate_fields_and_display():
    row = order(dose="0.02 mg/kg/hr", frequency="Continuous",
                admin="0.02 mg/kg/hr at " + STAMP)
    assert "dose_admin" not in row
    assert row["last_admin_rate"] == "0.02 mg/kg/hr"
    assert "Last Admin rate: 0.02 mg/kg/hr [" + STAMP + "]" in infusion_entry(row)
    assert "10 mg/50 mL" in infusion_entry(row)
    assert "Last given" not in infusion_entry(row)
