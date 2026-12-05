"""Display regressions for ordinary medication lines. All orders are synthetic."""
from copy import deepcopy
from datetime import datetime, timezone
from html import unescape
from io import BytesIO
import re

import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_pdf, handoff_text
from infusions import infusion_entry, is_infusion
from medications import format_medication, parse_medications
from models import new_sheet


NOW = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)


def order(name, dose, route="Intravenous", frequency="q1h PRN", **changes):
    result = parse_medications(
        "Medications:\n" + "\t".join((name, dose, route, frequency, "", "", ""))
    )
    assert not result.error, result.issues
    row = result.rows[0]
    row.update(section="Neurologic", **changes)
    return row


def plain(value):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", "", value))).strip()


@pytest.mark.parametrize("name,dose,route,frequency,expected", [
    (
        "vecuronium (Norcuron) injection 1.3 mg", "1.3 mg", "Intravenous", "q1h PRN",
        "vecuronium 1.3 mg | IV | Q1H PRN",
    ),
    (
        "HYDROmorphone 10 mg/50 mL NaCl 0.9 % NCS infusion syringe (neo/ped)",
        "0.024 mg/kg", "Intravenous", "q1h PRN",
        "HYDROmorphone 0.024 mg/kg ordered | IV | Q1H PRN\nLast given: UNK",
    ),
    (
        "gabapentin (Neurontin) 250 mg/5 mL solution 15 mg", "15 mg", "Per NJ Tube", "q8h SCH",
        "gabapentin 15 mg | Per NJ Tube | Q8H SCH",
    ),
    (
        "levetiracetam (Keppra) 100 mg/mL solution 200 mg", "200 mg", "Oral", "q12h",
        "levetiracetam 200 mg | Oral | Q12H",
    ),
])
def test_scheduled_and_prn_examples_use_short_name_and_actual_dose(name, dose, route, frequency, expected):
    row = order(name, dose, route, frequency)
    before = deepcopy(row)
    assert format_medication(row) == expected
    assert row == before


def test_different_absolute_and_weight_based_doses_are_both_retained():
    row = order("chlorothiazide (Diuril) injection 95 mg", "10 mg/kg (Dosing Weight)", frequency="q12h")
    rendered = format_medication(row)
    assert "95 mg" in rendered
    assert "10 mg/kg (Dosing Weight)" in rendered
    assert "9.5 mg/kg" not in rendered


@pytest.mark.parametrize("name,dose,route,needed", [
    ("lidocaine 4 % cream", "", "Topical", ("lidocaine", "4 %")),
    ("sodium chloride 3 % nebulizer solution 4 mL", "4 mL", "Nebulization", ("sodium chloride", "3 %", "4 mL")),
    ("gabapentin (Neurontin) 250 mg/5 mL solution", "0.3 mL", "Per NJ Tube", ("gabapentin", "250 mg/5 mL", "0.3 mL")),
    ("lidocaine 4 % cream", "1 g", "Topical", ("lidocaine", "4 %", "1 g")),
    ("nystatin 100000 units/g ointment", "1 g", "Topical", ("nystatin", "100000 units/g", "1 g")),
])
def test_missing_or_volume_only_dose_keeps_identifying_strength(name, dose, route, needed):
    row = order(name, dose, route)
    rendered = format_medication(row)
    for piece in needed:
        assert piece in rendered
    assert row["dose"] == dose


@pytest.mark.parametrize("name,dose,needed", [
    ("amoxicillin-clavulanate (Augmentin) 400-57 mg/5 mL suspension", "400 mg", ("amoxicillin", "clavulanate")),
    ("cholecalciferol (Vitamin D3) 400 units/mL solution", "400 units", ("cholecalciferol",)),
    ("divalproex sodium (Depakote ER) 250 mg tablet", "250 mg", ("divalproex", "ER")),
    ("potassium chloride (Klor-Con) 20 mEq ER tablet", "20 mEq", ("potassium chloride", "ER")),
    ("aspirin 81 mg EC tablet", "81 mg", ("aspirin", "EC")),
    ("amphotericin B (liposomal) 50 mg injection", "50 mg", ("amphotericin B", "liposomal")),
    ("[Oral route only] Synthetic (oral concentrated) solution 5 mg", "5 mg", ("[Oral route only]", "(oral concentrated)")),
])
def test_compaction_keeps_ingredients_and_meaningful_formulation_qualifiers(name, dose, needed):
    row = order(name, dose, frequency="q12h")
    rendered = format_medication(row)
    for piece in needed:
        assert piece.casefold() in rendered.casefold()
    assert dose in rendered


def test_status_prefixes_custom_wording_counts_and_calculated_dose_survive():
    row = order("[Held by provider] Followed by: midazolam (Versed) injection 2 mg", "2 mg")
    row["_dose_per_kg"] = "0.2 mg/kg/dose (DCW 10 kg)"
    row["_prn_count"] = 2
    before = deepcopy(row)
    rendered = format_medication(row)
    assert rendered.startswith("[Held by provider] Followed by: midazolam 2 mg")
    assert "Calc: 0.2 mg/kg/dose (DCW 10 kg)" in rendered
    assert "Q1H PRN × 2" in rendered
    assert row == before
    row["custom_text"] = "Keep this exact product 5 mg/mL | PRN"
    assert format_medication(row) == "Keep this exact product 5 mg/mL | PRN × 2"


def test_continuous_syringe_and_explicit_infusion_keep_their_original_display():
    name = "HYDROmorphone (Dilaudid) 10 mg/50 mL NaCl 0.9 % NCS infusion syringe (neo/ped)"
    row = order(name, "0.024 mg/kg/hr", frequency="Continuous", last_rate="0.66 mL/hr")
    before = deepcopy(row)
    assert is_infusion(row)
    assert format_medication(row) == name + " | Dose: 0.024 mg/kg/hr @ 0.66 mL/hr | Intravenous | Continuous"
    assert infusion_entry(row) == (
        name + "\nDose: 0.024 mg/kg/hr\nRecorded rate: 0.66 mL/hr\nIntravenous | Continuous"
    )
    assert row == before

    explicit = order(name, "0.024 mg/kg/hr", frequency="Continuous", infusion_mode="infusion")
    # A manually edited saved order can have a blank frequency even though
    # importing an incomplete Epic row is correctly rejected.
    explicit["frequency"] = ""
    assert is_infusion(explicit)
    assert format_medication(explicit) == name + " | Dose: 0.024 mg/kg/hr | Intravenous"


def test_continuous_nebulizer_and_stopped_infusion_keep_concentration_and_status():
    row = order("albuterol (2.5 mg/0.5 mL) solution", "10 mg/hr", "Nebulization", "Continuous")
    row["section"] = "Respiratory"
    assert is_infusion(row)
    assert format_medication(row) == "albuterol (2.5 mg/0.5 mL) solution | Dose: 10 mg/hr | Nebulization | Continuous"

    stopped = order("midazolam 50 mg/50 mL infusion", "0.1 mg/kg/hr", frequency="Continuous",
                    last_rate="1 mL/hr", last_admin_rate="", last_admin_time="12/05/26 0900", last_admin_status="stopped")
    rendered = infusion_entry(stopped)
    assert "midazolam 50 mg/50 mL infusion" in rendered
    assert "Last Admin: Stopped [12/05/26 0900]" in rendered
    assert "Recorded rate:" not in rendered


@pytest.mark.parametrize("kind", ["text", "html", "pdf"])
def test_each_handoff_export_shortens_prns_and_keeps_drip_product_and_rate(kind):
    prn = order("vecuronium (Norcuron) injection 1.3 mg", "1.3 mg")
    drip = order("midazolam (Versed) 50 mg/50 mL infusion", "0.1 mg/kg/hr", frequency="Continuous", last_rate="1 mL/hr")
    sheet = new_sheet("P4102")
    sheet["fields"]["Diagnoses"] = "Synthetic display example"
    sheet["medications"] = [prn, drip]
    before = deepcopy(sheet)
    if kind == "text":
        output = handoff_text(sheet, NOW)
    elif kind == "html":
        output = handoff_html(sheet, NOW)
    else:
        output = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(handoff_pdf(sheet, NOW))).pages)
    rendered = plain(output)
    assert "vecuronium 1.3 mg | IV | Q1H PRN" in rendered
    assert "Norcuron" not in rendered
    assert "midazolam (Versed) 50 mg/50 mL infusion" in rendered
    assert "Dose: 0.1 mg/kg/hr" in rendered
    assert "Recorded rate: 1 mL/hr" in rendered
    assert "Intravenous | Continuous" in rendered
    assert sheet == before
