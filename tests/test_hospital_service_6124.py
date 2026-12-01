"""Synthetic section-A hospital service, persistence, and output regressions."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from demographics import extract_hospital_service, hospital_service_text
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf
from importing import import_replacement, import_sections
from lab_windows import EASTERN, display_clock
from models import fields_with_medications, new_sheet, new_vault, save_sheet_in, validate_sheet
from parser import parse_smartphrase
from security import generate_key, open_vault, seal_vault


NOW = datetime(2026, 12, 1, 16, 0, tzinfo=EASTERN)
SERVICES = ("Ped Critical Care", "Ped Cardiothoracic Surgery")
DIAGNOSIS = "SYNTHETIC_TRAINING_DIAGNOSIS"


def block(letter, body):
    divider = letter * 24
    return divider + "\n" + body + "\n" + divider


def source(service=SERVICES[0], separator="\n"):
    body = "Diagnoses:\n1. " + DIAGNOSIS + "\n\nAge:\n22 m.o.\n\nSex:\nfemale"
    if service is not None:
        body += "\n\nHospital Service:" + separator + service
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


@pytest.mark.parametrize("service", SERVICES)
@pytest.mark.parametrize("separator", [" ", "\n"])
def test_service_is_extracted_without_changing_age_sex_or_diagnoses(service, separator):
    parsed = parse_smartphrase(source(service, separator))
    assert not parsed.invalid
    assert not parsed.diagnosis_error
    assert parsed.hospital_service == service
    assert parsed.hospital_service_present is True
    assert parsed.diagnoses == [DIAGNOSIS]
    assert parsed.demographics["age"] == "22 m.o."
    assert parsed.demographics["sex"].casefold() == "female"
    sheet = imported(source(service, separator))
    assert sheet["hospital_service"] == service
    assert sheet["fields"]["Diagnoses"] == DIAGNOSIS
    assert sheet["anthropometrics"]["age"] == "22 m.o."
    assert sheet["anthropometrics"]["sex"].casefold() == "female"


def test_crlf_and_blank_framing_lines_are_trimmed():
    body = ("Diagnoses:\r\n1. " + DIAGNOSIS + "\r\n\r\n"
            "Hospital Service:\r\n\r\n\tPed Cardiothoracic Surgery \t\r\n")
    extracted = extract_hospital_service(body)
    assert not extracted.error
    assert extracted.present is True
    assert extracted.service == SERVICES[1]
    assert DIAGNOSIS in extracted.remainder
    assert "Hospital Service" not in extracted.remainder
    assert SERVICES[1] not in extracted.remainder
    assert imported(block("a", body))["hospital_service"] == SERVICES[1]


@pytest.mark.parametrize("following", ["Age:\n22 m.o.", "Sex:\nfemale"])
def test_blank_service_does_not_consume_following_demographic_heading(following):
    body = "Diagnoses:\n1. " + DIAGNOSIS + "\nHospital Service:\n\n" + following
    extracted = extract_hospital_service(body)
    assert not extracted.error
    assert extracted.present is True
    assert extracted.service == ""
    assert following in extracted.remainder
    parsed = parse_smartphrase(block("a", body))
    assert not parsed.diagnosis_error
    assert parsed.diagnoses == [DIAGNOSIS]
    assert parsed.hospital_service == ""
    field = "age" if following.startswith("Age") else "sex"
    assert parsed.demographics[field]


@pytest.mark.parametrize("service", [None, "", " \t"])
def test_missing_or_blank_service_has_no_display(service):
    parsed = parse_smartphrase(source(service))
    assert parsed.hospital_service == ""
    assert parsed.hospital_service_present is (service is not None)
    sheet = imported(source(service))
    assert "hospital_service" not in sheet
    assert hospital_service_text(sheet) == ""
    assert "Hospital Service:" not in fields_with_medications(sheet)["Demographics / Weight"]


def test_service_only_a_import_is_successful_and_does_not_invent_a_diagnosis():
    result = import_replacement("P4102", block("a", "Diagnoses:\nHospital Service: " + SERVICES[0]),
                                new_vault()["settings"])
    assert not result.errors, result.errors
    assert result.sheet is not None
    assert result.imported
    assert result.sheet["hospital_service"] == SERVICES[0]
    assert result.sheet["fields"]["Diagnoses"] == ""


def test_transfer_replaces_the_old_service_and_preserves_manual_demographic_notes():
    previous = imported()
    previous["fields"]["Demographics / Weight"] = "Manual demographic note"
    before = deepcopy(previous)
    current = imported(source(SERVICES[1]), previous)
    assert current["hospital_service"] == SERVICES[1]
    assert current["fields"]["Demographics / Weight"] == "Manual demographic note"
    assert SERVICES[0] not in fields_with_medications(current)["Demographics / Weight"]
    assert previous == before


@pytest.mark.parametrize("service", [None, ""])
def test_successful_a_reimport_clears_a_previous_service_when_no_value_is_supplied(service):
    previous = imported()
    current = imported(source(service), previous)
    assert "hospital_service" not in current
    assert hospital_service_text(current) == ""
    assert previous["hospital_service"] == SERVICES[0]


def test_partial_import_without_a_retains_the_existing_service():
    previous = imported()
    current = imported(block("n", "Date of Admission: 12/01/2026"), previous)
    assert current["hospital_service"] == SERVICES[0]
    assert current["admission_date"] == "12/01/2026"


@pytest.mark.parametrize("bad_a", [
    "a" * 24 + "\nDiagnoses:\nHospital Service: Ped Cardiothoracic Surgery",
    block("a", "Diagnoses:\n1. NEW_SYNTHETIC_DIAGNOSIS\nSex: invalid\n"
          "Hospital Service: Ped Cardiothoracic Surgery"),
])
def test_failed_a_clears_stale_service_without_overwriting_previous_age_sex_or_diagnoses(bad_a):
    previous = imported()
    result = import_sections(previous, bad_a, new_vault()["settings"])
    assert result.errors
    assert result.sheet is not None
    assert "a" in result.sheet["import_warnings"]
    assert "hospital_service" not in result.sheet
    assert hospital_service_text(result.sheet) == ""
    assert result.sheet["anthropometrics"] == previous["anthropometrics"]
    assert result.sheet["fields"]["Diagnoses"] == previous["fields"]["Diagnoses"]
    result.sheet["import_warnings"].pop("a")
    assert hospital_service_text(result.sheet) == ""
    assert previous["hospital_service"] == SERVICES[0]


def test_full_replacement_without_service_does_not_reuse_previous_patient_state():
    previous = imported()
    result = import_replacement("P4102", source(None), new_vault()["settings"])
    assert not result.errors
    assert result.sheet is not None
    assert result.sheet["id"] != previous["id"]
    assert "hospital_service" not in result.sheet


def test_legacy_sheets_remain_valid_and_new_service_survives_encrypted_storage():
    legacy = new_sheet("P4104")
    assert "hospital_service" not in legacy
    assert hospital_service_text(legacy) == ""
    validate_sheet(legacy)
    current = imported()
    vault = save_sheet_in(save_sheet_in(new_vault(), legacy), current)
    key = generate_key()
    assert open_vault(seal_vault(vault, key), key) == vault


@pytest.mark.parametrize("value", [None, 42, {}, "Ped Critical Care\nOther service", "x" * 5000])
def test_invalid_persisted_service_is_rejected(value):
    sheet = new_sheet("P4102")
    sheet["hospital_service"] = value
    with pytest.raises(ValueError):
        validate_sheet(sheet)


@pytest.mark.parametrize("service", SERVICES)
def test_service_prints_once_in_demographics_in_every_export(service):
    sheet = imported(source(service))
    sheet["admission_date"] = "12/01/2026"
    sheet["fields"]["Demographics / Weight"] = "Manual demographic note"
    before = deepcopy(sheet)
    with display_clock(NOW):
        fields = fields_with_medications(sheet)
        outputs = [handoff_text(sheet, NOW), handoff_html(sheet, NOW),
                   pdf_text(handoff_pdf(sheet, NOW)), pdf_text(handoffs_pdf([sheet], NOW))]
    assert fields["Demographics / Weight"].count("Hospital Service: " + service) == 1
    assert "Manual demographic note" in fields["Demographics / Weight"]
    assert service not in fields["Diagnoses"]
    for output in outputs:
        assert output.count("Hospital Service:") == 1
        assert service in " ".join(output.split())
    assert sheet == before


def test_service_label_only_is_bold_and_source_value_is_html_escaped():
    sheet = imported(source("Ped & Surgical <review>"))
    markup = handoff_html(sheet, NOW)
    assert "<b>Hospital Service:</b> Ped &amp; Surgical &lt;review&gt;" in markup
    assert "<b>Ped" not in markup
    assert "<review>" not in markup
    assert "Hospital Service: Ped & Surgical <review>" in handoff_text(sheet, NOW)
