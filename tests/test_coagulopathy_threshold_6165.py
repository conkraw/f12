"""Synthetic regressions for the requested strict INR problem threshold."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from categories import placement
from exports import handoff_html, handoff_text
from lab_windows import display_clock
from labs import parse_labs
from medications import parse_medications
from models import fields_with_medications, new_sheet
from note_findings import clinical_note_candidates
from note_generator import generate_note
from problem_review import review_text, suggestions


NOW = datetime(2026, 12, 21, 17, tzinfo=timezone.utc)
TODAY = "12/21/2026 0800"
YESTERDAY = "12/20/2026 0800"
COAGULOPATHY_PHRASE = "@ACKZCOAGULOPATHY@"


def laboratory(*rows):
    sheet = new_sheet("P4102")
    sheet["admission_date"] = "12/01/2026"
    if rows:
        parsed = parse_labs("Labs:\n" + "\n".join("\t".join(row) for row in rows))
        assert not parsed.error, parsed.error
        sheet["labs"] = parsed.data
    return sheet


def automatic_results(sheet):
    problem_ids = {row["key"] for row in suggestions(sheet, NOW)}
    note_ids = {row["id"] for row in clinical_note_candidates(sheet, as_of=NOW)["candidates"]}
    return "coagulopathy" in problem_ids, "coagulopathy" in note_ids


@pytest.mark.parametrize("value,expected", [
    ("1.49", False),
    ("1.5", False),
    ("1.50 (H)", False),
    ("1.500*", False),
    ("1.5001", True),
    ("1.51 (H)", True),
    ("1.6", True),
    ("1.6*", True),
    (">1.5", True),
    (">1.4 (H)", False),
    ("≥1.5", False),
    ("≥1.6", True),
    ("<2.0 (H)", False),
    ("≤2.0", False),
])
def test_numeric_threshold_and_qualified_results_agree_across_problem_and_note_rules(value, expected):
    sheet = laboratory(("INR", value, TODAY))
    before = deepcopy(sheet)
    assert automatic_results(sheet) == (expected, expected)
    assert ("Coagulopathy" in review_text(sheet, NOW)) is expected
    assert sheet == before


@pytest.mark.parametrize("value", [
    "Pending", "Invalid", "Unknown", "NaN", "--", "1.7 pending", "1.7 clotted",
    "1.7 (H) hemolyzed", "1.7 (H) (L)", "1.7 (L)", "1.7 mg/dL",
])
def test_unusable_or_incompatible_inr_does_not_trigger(value):
    assert automatic_results(laboratory(("INR", value, TODAY))) == (False, False)


def test_missing_inr_does_not_trigger():
    assert automatic_results(laboratory()) == (False, False)


@pytest.mark.parametrize("newer", ["1.4 (H)", "1.5", "Pending", "1.7 (H) hemolyzed"])
@pytest.mark.parametrize("reverse", [False, True])
def test_newer_normal_or_unusable_inr_supersedes_old_high(newer, reverse):
    rows = [("INR", "2.1 (H)", YESTERDAY), ("INR", newer, TODAY)]
    if reverse:
        rows.reverse()
    assert automatic_results(laboratory(*rows)) == (False, False)


@pytest.mark.parametrize("inr", [None, "1.3 (H)", "1.5 (H)"])
def test_other_coagulation_abnormalities_cannot_replace_an_eligible_inr(inr):
    rows = [("PT", "19 (H)", TODAY), ("APTT", "60 (H)", TODAY),
            ("FIBRINOGEN", "95 (L)", TODAY)]
    if inr is not None:
        rows.append(("INR", inr, TODAY))
    assert automatic_results(laboratory(*rows)) == (False, False)


def test_laboratory_import_warning_suppresses_retained_high_inr():
    sheet = laboratory(("INR", "1.6 (H)", TODAY))
    sheet["import_warnings"] = {"g": "Not updated"}
    assert automatic_results(sheet) == (False, False)


@pytest.mark.parametrize("value,expected", [("1.5 (H)", False), ("1.51", True)])
@pytest.mark.parametrize("note_type", ["progress", "attestation"])
def test_handoff_problems_and_generated_note_use_the_same_cutoff(value, expected, note_type):
    sheet = laboratory(("INR", value, TODAY))
    before = deepcopy(sheet)
    with display_clock(NOW):
        plain = handoff_text(sheet, printed_at=NOW)
        html = handoff_html(sheet, printed_at=NOW)
        note = generate_note(sheet, note_type=note_type)
    assert ("Problems: Coagulopathy" in plain) is expected
    assert ('class="band problem-review"' in html) is expected
    assert (COAGULOPATHY_PHRASE in note["selected_plan_tokens"]) is expected
    assert (COAGULOPATHY_PHRASE in note["text"]) is expected
    assert sheet == before


def test_phytonadione_preserves_medication_heading_without_creating_a_problem():
    sheet = laboratory(("INR", "1.5 (H)", TODAY))
    parsed = parse_medications("phytonadione (VITAMIN K1) injection\t1 mg\tIntravenous\tDaily")
    assert not parsed.error, parsed.error
    sheet["medications"] = parsed.rows
    before = deepcopy(sheet)
    assert placement(sheet["medications"][0])["id"] == "group:coagulopathy"
    assert automatic_results(sheet) == (False, False)
    with display_clock(NOW):
        fields = fields_with_medications(sheet)
        plain = handoff_text(sheet, printed_at=NOW)
        note = generate_note(sheet, note_type="attestation")
    assert "Coagulopathy\nphytonadione" in fields["Hematology"]
    assert "Coagulopathy\nphytonadione" in plain
    assert "Problems: Coagulopathy" not in plain
    assert COAGULOPATHY_PHRASE not in note["selected_plan_tokens"]
    assert sheet == before


def test_documented_diagnosis_and_explicit_note_selection_are_preserved():
    sheet = laboratory(("INR", "1.2", TODAY))
    sheet["fields"]["Diagnoses"] = "Coagulopathy"
    before = deepcopy(sheet)
    with display_clock(NOW):
        documented = generate_note(sheet, note_type="attestation")
        plain = handoff_text(sheet, printed_at=NOW)
    assert COAGULOPATHY_PHRASE in documented["selected_plan_tokens"]
    assert "DIAGNOSES\nCoagulopathy" in plain
    assert sheet == before
    manual_sheet = laboratory(("INR", "1.2", TODAY))
    with display_clock(NOW):
        manual = generate_note(manual_sheet, selected_ids=["coagulopathy"], note_type="attestation")
    assert COAGULOPATHY_PHRASE in manual["selected_plan_tokens"]
    assert manual_sheet["fields"]["Diagnoses"] == ""
