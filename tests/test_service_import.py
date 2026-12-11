"""Explicit service labels reach the handoff and education eligibility."""
from copy import deepcopy
from datetime import datetime
from html import unescape
from io import BytesIO
import re
import unittest

from pypdf import PdfReader

from demographics import extract_a_demographics, hospital_service_text
from education_rules import matching_topic_ids
from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement, import_sections
from lab_windows import EASTERN
from models import new_vault, validate_sheet
from safety_cover_render import safety_cover_html


NOW = datetime(2026, 12, 11, 9, tzinfo=EASTERN)
TOPIC = {"id": "synthetic_asthma_education", "enabled": True, "match_mode": "any",
         "rules": [{"kind": "diagnosis", "value": "asthma", "match": "contains"}]}


def source(metadata=""):
    return "aaaaaaaa\nDiagnoses:\n1. Asthma\n" + metadata + "\naaaaaaaa\n"


class ServiceImportTests(unittest.TestCase):
    def setUp(self):
        self.settings = new_vault()["settings"]

    def imported(self, metadata=""):
        result = import_replacement("R9001", source(metadata), self.settings)
        self.assertEqual(result.errors, [])
        self.assertIsNotNone(result.sheet)
        return result.sheet

    def test_service_alias_prints_in_patient_handoff_and_controls_cts_exclusion(self):
        for service, expected in (("PICU", [TOPIC["id"]]),
                                  ("Pediatric Cardiothoracic Surgery", [])):
            with self.subTest(service=service):
                sheet = self.imported("Service: " + service)
                self.assertEqual(sheet["hospital_service"], service)
                self.assertEqual(sheet["fields"]["Diagnoses"], "Asthma")
                validate_sheet(sheet)
                before = deepcopy(sheet)
                display = "Hospital Service: " + service
                self.assertIn(display, handoff_text(sheet, NOW))
                html_text = unescape(re.sub(r"<[^>]*>", "", handoff_html(sheet, NOW)))
                self.assertIn(display, html_text)
                pdf = PdfReader(BytesIO(handoff_pdf(sheet, NOW)))
                pdf_text = "".join(page.extract_text() for page in pdf.pages)
                self.assertIn("".join(display.split()), "".join(pdf_text.split()))
                self.assertNotIn(display, safety_cover_html([sheet], NOW))
                self.assertEqual(matching_topic_ids([TOPIC], [sheet], as_of=NOW), expected)
                self.assertEqual(sheet, before)

    def test_existing_heading_next_line_and_equivalent_labels_are_preserved(self):
        for metadata in ("Hospital Service: PICU", "Service:\n\nPICU",
                         " service\uff1a  PICU ", "Service: PICU\nHospital Service: picu"):
            with self.subTest(metadata=metadata):
                sheet = self.imported(metadata)
                self.assertEqual(sheet["hospital_service"].casefold(), "picu")
                self.assertEqual(sheet["fields"]["Diagnoses"], "Asthma")

    def test_blank_service_never_consumes_neighboring_metadata_or_diagnoses(self):
        for body in ("Service:\nLevel of Care: Intensive Care\n1. Asthma",
                     "Service:\n1. Asthma", "Service:\naaaaaaaa"):
            with self.subTest(body=body):
                parsed = extract_a_demographics(body)
                self.assertFalse(parsed.error)
                self.assertTrue(parsed.present)
                self.assertEqual(parsed.service, "")
                self.assertIn("1. Asthma" if "Asthma" in body else "aaaaaaaa", parsed.remainder)
        sheet = self.imported("Service:\nLevel of Care: Intensive Care")
        self.assertNotIn("hospital_service", sheet)
        self.assertEqual(sheet["level_of_care"], "Intensive Care")

    def test_unrelated_service_text_does_not_create_a_service_field(self):
        for text in ("Consult Service: PICU", "Service requested: PICU",
                     "Notes: Service: Pediatric Cardiothoracic Surgery",
                     "Respiratory therapy service: PICU"):
            with self.subTest(text=text):
                parsed = extract_a_demographics(text)
                self.assertFalse(parsed.present)
                self.assertEqual(parsed.service, "")
                self.assertEqual(parsed.remainder, text)
        result = import_replacement("R9001", source() + "Service: Pediatric Cardiothoracic Surgery\n",
                                    self.settings)
        self.assertIsNotNone(result.sheet)
        self.assertNotIn("hospital_service", result.sheet)
        self.assertEqual(matching_topic_ids([TOPIC], [result.sheet], as_of=NOW), [TOPIC["id"]])

    def test_replacement_without_service_never_keeps_the_prior_cts_label(self):
        previous = self.imported("Service: Pediatric Cardiothoracic Surgery")
        before = deepcopy(previous)
        for metadata in ("", "Service: Unknown", "Service: --"):
            with self.subTest(metadata=metadata):
                replacement = self.imported(metadata)
                self.assertNotEqual(replacement["id"], previous["id"])
                self.assertNotIn("hospital_service", replacement)
                self.assertEqual(hospital_service_text(replacement), "")
                self.assertNotIn("Hospital Service:", handoff_text(replacement, NOW))
                self.assertEqual(matching_topic_ids([TOPIC], [replacement], as_of=NOW), [TOPIC["id"]])
        updated = import_sections(previous, source("Service: PICU"), self.settings)
        self.assertEqual(updated.errors, [])
        self.assertEqual(updated.sheet["hospital_service"], "PICU")
        self.assertEqual(previous, before)

    def test_conflicting_or_invalid_new_service_clears_stale_saved_service(self):
        previous = self.imported("Hospital Service: PICU")
        before = deepcopy(previous)
        for metadata in ("Service: PICU\nHospital Service: Pediatric Cardiothoracic Surgery",
                         "Service: " + "x" * 201):
            with self.subTest(metadata=metadata):
                result = import_sections(previous, source(metadata), self.settings)
                self.assertTrue(result.errors)
                self.assertIn("a", result.sheet["import_warnings"])
                self.assertNotIn("hospital_service", result.sheet)
                self.assertEqual(hospital_service_text(result.sheet), "")
                self.assertNotIn("Hospital Service:", handoff_text(result.sheet, NOW))
        self.assertEqual(previous, before)


if __name__ == "__main__":
    unittest.main()
