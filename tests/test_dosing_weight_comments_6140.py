"""Regression coverage for recorded dosing weights with Epic order comments.

All source rows are synthetic. Medication dose calculations are not involved.
"""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from demographics import separate_dosing_weight
from exports import handoff_html, handoff_pdf, handoff_text
from import_review import diagnostic
from importing import import_sections
from models import new_sheet, new_vault, validate_sheet
from observations import parse_nutrition
from style_assert_helpers import without_style_tags


COMMENT = "Verbal orders from CT Surg PA SYNTHETIC_PROVIDER to input med dose weight"
DOSE = "9.5 kg   " + COMMENT
MEASURED = (
    "NUTRITION:\n"
    "Wt Readings from Last 1 Encounters:\n"
    "01/02/26\t10.3 kg (53%, Z= 0.07)*\n"
    "* Growth percentiles are based on a synthetic chart.\n"
)


def nutrition_source(dose=DOSE):
    return (
        MEASURED + "\nDosing Weight:   \nDosing Weight  \n Dosing \n "
        + dose + "\n 11 days ago \n"
    )


def i_block(dose=DOSE, with_measurements=True):
    source = nutrition_source(dose)
    if with_measurements:
        source += (
            "\nBMI:\nBody mass index is 15.98 kg/m².\n"
            "BMI Age: 14 m.o.\n"
            "\nHeight:\nLength: 74 cm (2' 5.13\")\n"
            "\nBSA:\nBody surface area is 0.42 meters squared.\n"
            "\nHead Circumference:\n\nAbdominal Circumference:\n"
        )
    return "iiiiiiiiiiii\n" + source + "\niiiiiiiiiiii"


def import_i(dose=DOSE, sheet=None):
    return import_sections(
        sheet or new_sheet("P4102"), i_block(dose), new_vault()["settings"]
    )


@pytest.mark.parametrize("line_end", ["\n", "\r\n", "\r"])
def test_multiline_documented_weight_accepts_clipboard_line_endings(line_end):
    source = nutrition_source().replace("\n", line_end)
    result = separate_dosing_weight(source)
    assert not result.error
    assert result.dosing_weight == "9.5 kg"
    assert "10.3 kg" in result.measured_block
    assert "9.5 kg" not in result.measured_block
    assert "SYNTHETIC_PROVIDER" not in result.measured_block


@pytest.mark.parametrize("comment", [COMMENT, COMMENT.lower(), COMMENT.replace(" ", "\t")])
def test_same_line_comment_is_metadata_not_part_of_stored_weight(comment):
    result = parse_nutrition(MEASURED + "\nDosing Weight: 9.5 kg " + comment)
    assert not result.error
    assert result.dosing_weight == "9.5 kg"
    assert result.data == {"weight": "10.3 kg", "z_score": "0.07", "include": True}


def test_nonbreaking_space_between_weight_and_comment():
    result = parse_nutrition(nutrition_source(DOSE.replace(" ", "\u00a0")))
    assert not result.error
    assert result.dosing_weight == "9.5 kg"
    assert result.data["weight"] == "10.3 kg"


def test_full_i_import_preserves_both_weights_and_measurements():
    result = import_i()
    assert not result.errors, result.errors
    assert not result.skipped
    assert "i" not in result.sheet["import_warnings"]
    assert result.sheet["nutrition"] == {"weight": "10.3 kg", "z_score": "0.07", "include": True}
    assert result.sheet["dosing_weight"] == "9.5 kg"
    assert result.sheet["anthropometrics"]["height"] == "74 cm"
    assert result.sheet["anthropometrics"]["bmi"] == "15.98 kg/m²"
    assert result.sheet["anthropometrics"]["bsa"] == "0.42 m²"
    assert "SYNTHETIC_PROVIDER" not in str(result.sheet)
    assert "11 days ago" not in str(result.sheet)
    validate_sheet(result.sheet)


@pytest.mark.parametrize("old_dose", ["", "8 kg"])
def test_successful_reimport_replaces_none_or_old_value_and_clears_i_warning(old_dose):
    current = new_sheet("P4102")
    current["nutrition"] = {"weight": "10 kg", "z_score": "", "include": True}
    current["dosing_weight"] = old_dose
    current["import_warnings"]["i"] = [diagnostic("i", "section_parse_failed")]
    current["import_warnings"]["r"] = [diagnostic("r", "section_parse_failed", action="orders_hidden")]
    before = deepcopy(current)
    result = import_i(sheet=current)
    assert not result.errors
    assert current == before
    assert result.sheet["dosing_weight"] == "9.5 kg"
    assert result.sheet["nutrition"]["weight"] == "10.3 kg"
    assert "i" not in result.sheet["import_warnings"]
    assert result.sheet["import_warnings"]["r"] == before["import_warnings"]["r"]
    assert "Dosing weight: none" not in handoff_text(result.sheet)


def test_text_html_and_pdf_display_distinct_weights_without_order_metadata():
    result = import_i()
    assert not result.errors, result.errors
    pdf = PdfReader(BytesIO(handoff_pdf(result.sheet)))
    outputs = (
        handoff_text(result.sheet),
        without_style_tags(handoff_html(result.sheet)),
        "\n".join(page.extract_text() for page in pdf.pages),
    )
    for output in outputs:
        assert "Weight: 10.3 kg" in output
        assert "Dosing weight: 9.5 kg" in output
        assert "Dosing weight: none" not in output
        assert "Verbal orders" not in output
        assert "SYNTHETIC_PROVIDER" not in output
        assert "11 days ago" not in output


@pytest.mark.parametrize("dose", ["", "none", "--"])
def test_missing_dosing_weight_clears_previous_value_without_measured_fallback(dose):
    current = new_sheet("P4102")
    current["dosing_weight"] = "8 kg"
    result = import_i(dose, current)
    assert not result.errors
    assert result.sheet["dosing_weight"] == ""
    assert result.sheet["nutrition"]["weight"] == "10.3 kg"
    text = handoff_text(result.sheet)
    assert "Dosing weight: none" in text
    assert "Dosing weight: 8 kg" not in text
    assert "Dosing weight: 10.3 kg" not in text


@pytest.mark.parametrize("dose", [
    "0 kg " + COMMENT,
    "-9.5 kg " + COMMENT,
    "9.5 " + COMMENT,
    "9.5 kg/hr " + COMMENT,
    "9.5 kg unknown",
    "9.5 kg Verbal orders from SYNTHETIC_PROVIDER to discontinue med dose weight",
    "9.5 kg Verbal orders from SYNTHETIC_PROVIDER not to input med dose weight",
    "9.5 kg Verbal orders from SYNTHETIC_PROVIDER to not record this value but to input med dose weight",
    "9.5 kg Verbal orders from SYNTHETIC_PROVIDER don't use this value to input med dose weight",
    "9.5 kg " + COMMENT + " but this is incorrect",
    "9.5 kg " + COMMENT + " instead use 8 kg",
    "9.5 kg Verbal orders from SYNTHETIC_PROVIDER (prior 8 kg) to input med dose weight",
])
def test_invalid_or_conflicting_comment_is_not_silently_accepted(dose):
    result = import_i(dose)
    assert result.errors
    assert "i" in result.skipped
    assert "i" in result.sheet["import_warnings"]
    assert result.sheet["dosing_weight"] == ""
    assert result.sheet["nutrition"] is None
    assert "SYNTHETIC_PROVIDER" not in str(result.diagnostics) + str(result.errors)
    assert "Dosing weight: 9.5 kg" not in handoff_text(result.sheet)


def test_two_different_undated_dosing_rows_still_require_review():
    result = separate_dosing_weight(nutrition_source() + "8 kg " + COMMENT)
    assert result.error
    assert result.dosing_weight == ""


def test_dated_documented_rows_still_select_latest_date():
    result = separate_dosing_weight(
        "Dosing Weight:\n01/01/26 10 kg " + COMMENT
        + "\n01/02/26 9.5 kg " + COMMENT
    )
    assert not result.error
    assert result.dosing_weight == "9.5 kg"
    assert result.issues


def test_comment_without_explicit_leading_weight_does_not_supply_a_weight():
    result = parse_nutrition(
        MEASURED + "\nDosing Weight:\n"
        "Verbal orders from SYNTHETIC_PROVIDER to input 9.5 kg med dose weight"
    )
    assert result.error
    assert result.dosing_weight == ""


def test_dosing_only_comment_never_creates_measured_weight():
    result = parse_nutrition("NUTRITION:\nDosing Weight: " + DOSE)
    assert not result.error
    assert result.dosing_weight == "9.5 kg"
    assert result.data is None
