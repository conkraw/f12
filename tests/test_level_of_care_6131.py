"""Synthetic section-A level-of-care import, persistence, and output checks."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from demographics import level_of_care_text
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf
from importing import import_replacement, import_sections
from lab_windows import EASTERN, display_clock
from models import fields_with_medications, new_sheet, new_vault, save_sheet_in, validate_sheet
from parser import parse_smartphrase
from security import generate_key, open_vault, seal_vault


NOW = datetime(2026, 12, 2, 16, 0, tzinfo=EASTERN)
DIAGNOSIS = "SYNTHETIC_TRAINING_DIAGNOSIS"
SERVICE = "Ped Critical Care"


def block(letter, body):
    divider = letter * 24
    return divider + "\n" + body + "\n" + divider


def source(value="Intensive Care [3]", separator="\n"):
    body = ("Diagnoses:\n1. " + DIAGNOSIS
            + "\n\nAge:\n22 m.o.\n\nSex:\nfemale"
            + "\n\nHospital Service:\n" + SERVICE)
    if value is not None:
        body += "\n\nLevel of Care:" + separator + value
    return block("a", body)


def imported(text=None, previous=None):
    with display_clock(NOW):
        result = import_sections(previous or new_sheet("P4102"),
                                 source() if text is None else text,
                                 new_vault()["settings"])
    assert not result.errors, result.errors
    assert result.sheet is not None
    validate_sheet(result.sheet)
    return result.sheet


def pdf_text(data):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)


@pytest.mark.parametrize("value,expected", [
    ("Intensive Care [3]", "Intensive Care"),
    ("Unlisted monitoring tier [483]", "Unlisted monitoring tier"),
    ("Already descriptive", "Already descriptive"),
])
@pytest.mark.parametrize("separator", [" ", "\n\n\t"])
def test_description_only_is_imported_without_changing_other_a_fields(value, expected, separator):
    parsed = parse_smartphrase(source(value, separator))
    assert not parsed.invalid
    assert not parsed.diagnosis_error
    assert parsed.level_of_care_present is True
    assert parsed.level_of_care == expected
    assert parsed.hospital_service == SERVICE
    assert parsed.diagnoses == [DIAGNOSIS]
    assert parsed.demographics == {"age": "22 m.o.", "sex": "Female"}
    sheet = imported(source(value, separator))
    assert sheet["level_of_care"] == expected
    assert sheet["hospital_service"] == SERVICE
    assert sheet["fields"]["Diagnoses"] == DIAGNOSIS
    assert sheet["anthropometrics"]["age"] == "22 m.o."
    assert sheet["anthropometrics"]["sex"] == "Female"


@pytest.mark.parametrize("value", [None, "", " \t", "[3]"])
def test_missing_blank_or_code_only_value_does_not_display_a_level(value):
    parsed = parse_smartphrase(source(value))
    assert not parsed.diagnosis_error
    assert parsed.level_of_care_present is (value is not None)
    assert parsed.level_of_care == ""
    sheet = imported(source(value))
    assert "level_of_care" not in sheet
    assert "Level of Care:" not in fields_with_medications(sheet)["Demographics / Weight"]
    assert sheet["fields"]["Diagnoses"] == DIAGNOSIS


@pytest.mark.parametrize("body,expected_level,expected_service", [
    ("Hospital Service:\n\nLevel of Care:\nIntensive Care [3]", "Intensive Care", ""),
    ("Level of Care:\n\nHospital Service:\n" + SERVICE, "", SERVICE),
    ("Level of Care:\nIntensive Care [3]\nHospital Service:\n", "Intensive Care", ""),
    ("Hospital Service:\n" + SERVICE + "\nLevel of Care:\n", "", SERVICE),
])
def test_blank_neighboring_fields_remain_separate_in_either_order(body, expected_level, expected_service):
    text = block("a", "Diagnoses:\n1. " + DIAGNOSIS + "\n" + body)
    parsed = parse_smartphrase(text)
    assert not parsed.diagnosis_error
    assert parsed.diagnoses == [DIAGNOSIS]
    assert parsed.level_of_care == expected_level
    assert parsed.hospital_service == expected_service
    sheet = imported(text)
    assert sheet.get("level_of_care", "") == expected_level
    assert sheet.get("hospital_service", "") == expected_service


@pytest.mark.parametrize("following,key,expected", [
    ("Age:\n22 m.o.", "age", "22 m.o."),
    ("Sex:\nfemale", "sex", "Female"),
])
def test_blank_level_does_not_consume_following_age_or_sex(following, key, expected):
    parsed = parse_smartphrase(block("a", "Diagnoses:\n1. " + DIAGNOSIS
                                    + "\nLevel of Care:\n\n" + following))
    assert not parsed.diagnosis_error
    assert parsed.level_of_care == ""
    assert parsed.demographics[key] == expected
    assert parsed.diagnoses == [DIAGNOSIS]


def test_level_only_a_import_is_successful_without_inventing_a_diagnosis():
    result = import_replacement("P4102", block("a", "Diagnoses:\nLevel of Care:\nIntensive Care [3]"),
                                new_vault()["settings"])
    assert not result.errors, result.errors
    assert result.sheet is not None
    assert result.imported
    assert result.sheet["level_of_care"] == "Intensive Care"
    assert result.sheet["fields"]["Diagnoses"] == ""


def test_a_reimport_updates_level_and_preserves_manual_demographics():
    previous = imported()
    previous["fields"]["Demographics / Weight"] = "Synthetic manual demographic note"
    before = deepcopy(previous)
    current = imported(source("Acute Care [2]"), previous)
    assert current["level_of_care"] == "Acute Care"
    assert current["fields"]["Demographics / Weight"] == "Synthetic manual demographic note"
    assert "Intensive Care" not in fields_with_medications(current)["Demographics / Weight"]
    assert previous == before


@pytest.mark.parametrize("value", [None, "", "[3]"])
def test_successful_a_reimport_without_description_clears_previous_level(value):
    previous = imported()
    current = imported(source(value), previous)
    assert "level_of_care" not in current
    assert "Level of Care:" not in fields_with_medications(current)["Demographics / Weight"]
    assert previous["level_of_care"] == "Intensive Care"


def test_non_a_partial_update_retains_existing_level():
    previous = imported()
    current = imported(block("n", "Date of Admission: 12/02/2026"), previous)
    assert current["level_of_care"] == "Intensive Care"
    assert current["admission_date"] == "12/02/2026"


@pytest.mark.parametrize("bad_a", [
    "a" * 24 + "\nDiagnoses:\nLevel of Care: Acute Care [2]",
    block("a", "Diagnoses:\n1. DIFFERENT_SYNTHETIC_DIAGNOSIS\nSex: invalid\nLevel of Care: Acute Care [2]"),
])
def test_failed_a_removes_stale_level_without_changing_prior_age_sex_or_diagnoses(bad_a):
    previous = imported()
    result = import_sections(previous, bad_a, new_vault()["settings"])
    assert result.errors
    assert result.sheet is not None
    assert "a" in result.sheet["import_warnings"]
    assert "level_of_care" not in result.sheet
    assert result.sheet["anthropometrics"] == previous["anthropometrics"]
    assert result.sheet["fields"]["Diagnoses"] == previous["fields"]["Diagnoses"]
    result.sheet["import_warnings"].pop("a")
    assert "Level of Care:" not in fields_with_medications(result.sheet)["Demographics / Weight"]
    assert previous["level_of_care"] == "Intensive Care"


def test_legacy_sheet_and_level_description_survive_encrypted_storage():
    legacy = new_sheet("P4104")
    assert "level_of_care" not in legacy
    validate_sheet(legacy)
    current = imported()
    vault = save_sheet_in(save_sheet_in(new_vault(), legacy), current)
    key = generate_key()
    assert open_vault(seal_vault(vault, key), key) == vault


@pytest.mark.parametrize("description,label", [
    ("Intensive Care", "ICU"),
    ("Intermediate Care", "PIMCU"),
    ("Med Surg", "Med Surg"),
])
def test_level_prints_once_in_demographics_in_text_html_and_pdf(description, label):
    sheet = imported(source(description + " [3]"))
    before = deepcopy(sheet)
    with display_clock(NOW):
        fields = fields_with_medications(sheet)
        outputs = [handoff_text(sheet, NOW), handoff_html(sheet, NOW),
                   pdf_text(handoff_pdf(sheet, NOW)), pdf_text(handoffs_pdf([sheet], NOW))]
    assert fields["Demographics / Weight"].count("Level of Care: " + label) == 1
    assert "Level of Care" not in fields["Diagnoses"]
    for output in outputs:
        assert output.count("Level of Care:") == 1
        assert label in " ".join(output.split())
        assert "[3]" not in output
    assert sheet == before


@pytest.mark.parametrize("value,label", [
    ("intensive care", "ICU"),
    ("INTENSIVE CARE [3]", "ICU"),
    ("intermediate care", "PIMCU"),
    (" Intermediate  Care [ 42 ] ", "PIMCU"),
    ("MED SURG", "Med Surg"),
    ("med surg [1]", "Med Surg"),
    ("Unlisted monitoring tier [483]", "Unlisted monitoring tier"),
    ("Special & Complex <review>", "Special & Complex <review>"),
    ("Intensive Care Unit", "Intensive Care Unit"),
    ("Monitoring [review]", "Monitoring [review]"),
])
def test_display_labels_are_case_insensitive_and_keep_unknown_descriptions(value, label):
    sheet = {"level_of_care": value}
    before = deepcopy(sheet)
    assert level_of_care_text(sheet) == "Level of Care: " + label
    assert sheet == before


@pytest.mark.parametrize("value", [None, "", " \t", "[3]", " [ 3 ] "])
def test_empty_saved_level_does_not_create_a_display_label(value):
    sheet = {"level_of_care": value}
    before = deepcopy(sheet)
    assert level_of_care_text(sheet) == ""
    assert level_of_care_text({}) == ""
    assert sheet == before


@pytest.mark.parametrize("description,label", [
    ("Intensive Care [3]", "ICU"),
    ("Intermediate Care [2]", "PIMCU"),
    ("Med Surg [1]", "Med Surg"),
])
def test_archived_descriptions_use_current_display_labels_without_reimport(description, label):
    sheet = imported()
    sheet["level_of_care"] = description
    vault = save_sheet_in(new_vault(), sheet)
    key = generate_key()
    restored = open_vault(seal_vault(vault, key), key)["rooms"][sheet["room"]]
    before = deepcopy(restored)
    assert restored["level_of_care"] == description
    with display_clock(NOW):
        assert "Level of Care: " + label in fields_with_medications(restored)["Demographics / Weight"]
        assert "Level of Care: " + label in handoff_text(restored, NOW)
        markup = handoff_html(restored, NOW)
        assert label in markup
        assert description not in markup
    assert restored == before


def test_level_description_is_html_escaped_and_plain_text_is_preserved():
    sheet = imported(source("Special & Complex <review> [73]"))
    markup = handoff_html(sheet, NOW)
    assert "Special &amp; Complex &lt;review&gt;" in markup
    assert "<review>" not in markup
    assert "[73]" not in markup
    assert "Level of Care: Special & Complex <review>" in handoff_text(sheet, NOW)
