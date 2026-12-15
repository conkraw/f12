"""Synthetic supplemental gas imports and rendering. No clinical records."""
from datetime import datetime, timedelta
from html import unescape
from io import BytesIO
import re
import unittest
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from batching import available_handoffs
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf, handoffs_html, pdf_content_signature
from importing import import_replacement, import_sections
from lab_windows import display_clock, nitric_oxide_summary
from models import ValidationError, fields_with_medications, new_vault, validate_sheet, save_sheet_in
from nitric_oxide import parse_nitric_oxide
from security import generate_key, seal_vault, open_vault

AT = datetime(2026, 10, 10, 12, 0, tzinfo=ZoneInfo("America/New_York"))
GAS = "Supplemental Gases:\nSupplemental Gases: Nitric Oxide\n"
SET = "Parts per Million Nitric Oxide Set: "
SAMPLE = GAS + "FiO2 (%): 90 %\n" + SET + "5 ppm\nParts per Million Nitric Oxide Measured: 4.7 ppm"
LABS = ("LABS:\nLab Results\nComponent\tValue\tDate\n"
        "METHB\t1.9\t10/10/2026 0740\nMETHB\t0.8 % (H)\t10/10/2026 1045\n"
        "METHB\tPending\t10/10/2026 1130\nO2SATV\t68 %\t10/10/2026 0945")
HISTORY = ("Invasive Ventilation:\nMode: Vent Mode: Volume Targeted PC - IMV\n"
           "Set TV: Vt (Set, mL): 180 mL\nAll Vent Modes:\n"
           "\t10/10/26 0815\t10/10/26 1135\nOther\n"
           "Vent Mode\tVolume Targeted PC - IMV\tVolume Targeted PC - IMV\n\n")


def block(letter, body):
    return letter * 12 + "\n" + body + "\n" + letter * 12 + "\n"


def imported(c=SAMPLE, g=LABS, d=""):
    result = import_replacement("P4102", block("c", c) + (block("d", d) if d else "")
                                + (block("g", g) if g else ""), new_vault()["settings"])
    if result.errors:
        raise AssertionError(result.errors)
    return result.sheet


def pdf_text(document):
    return " ".join(page.extract_text() for page in PdfReader(BytesIO(document)).pages)


class NitricOxideTests(unittest.TestCase):
    def test_set_only_with_and_without_vent(self):
        for c in (SAMPLE, HISTORY + SAMPLE):
            sheet = imported(c)
            with display_clock(AT):
                fields = fields_with_medications(sheet)
            self.assertIn("Nitric Oxide Therapy:\nNO @ 5 ppm\nMethemoglobin: 0.8 % (H) [10/10/2026 1045]",
                          fields["Respiratory"])
            self.assertNotIn("4.7 ppm", str(fields))
            self.assertNotIn("Methemoglobin", fields["Cardiovascular"])
            self.assertIn("SvO2: 68 %", fields["Cardiovascular"])
            self.assertNotIn("METHB", fields["Lab Results / Trends"])
            if c.startswith("Invasive"):
                self.assertIn("PRVC", fields["Respiratory"])

    def test_inactive_or_unrelated_gases_do_not_change_cv(self):
        for source in ("Supplemental Gases:\nSupplemental Gases\nFiO2 (%): 60 %",
                       GAS + SET + "0 ppm", GAS + SET + "0.0 PPM",
                       "Supplemental Gases: Heliox\n" + SET + "5 ppm",
                       SET + "5 ppm", "Supplemental Gases: Nitric Oxide discontinued\n" + SET + "4 ppm",
                       "Supplemental Gases: None\n" + GAS + SET + "12 ppm"):
            sheet = imported("Invasive Ventilation:\n" + source)
            self.assertNotIn("nitric_oxide_ppm", sheet)
            with display_clock(AT):
                self.assertIn("Methemoglobin: 0.8 % (H)", fields_with_medications(sheet)["Cardiovascular"])

    def test_no_guess_when_set_absent_conflicting_or_bad(self):
        for source in ("Parts per Million Nitric Oxide Measured: 6 ppm", SET + "5 ppm\n" + SET + "7 ppm",
                       SET + "5 %", SET + "5-10 ppm", SET + "-1 ppm", "FiO2 (%): 90 %",
                       "Parts per Million Nitrogen Dioxide Set: 0.01 ppm", SET + "5 ppm (prior)",
                       "Home Ventilator Settings:\n" + SET + "7 ppm"):
            sheet = imported(GAS + source)
            self.assertEqual(sheet.get("nitric_oxide_ppm"), "")
            summary = nitric_oxide_summary(sheet, AT)
            self.assertIn("NO setpoint unavailable\nMethemoglobin: 0.8", summary)
            self.assertNotIn("NO @", summary)

    def test_wrapped_values_decimal_and_duplicate_readings(self):
        self.assertEqual(parse_nitric_oxide("Supplemental Gases: Supplemental Gases: Nitric Oxide\n" + SET + "2 ppm"), "2")
        self.assertEqual(parse_nitric_oxide(GAS + SET + "(S) 2.5 ppm\n" + SET + "2.5 ppm"), "2.5")
        self.assertEqual(parse_nitric_oxide("Supplemental Gases:\nNitric Oxide\n" + SET + "\n.5 PPM"), "0.5")
        self.assertEqual(parse_nitric_oxide("supplemental gases\tNitric Oxide\n"
                                            "Parts Per Million Nitric Oxide Set\t1ppm"), "1")

    def test_setting_cannot_cross_subsections(self):
        self.assertEqual(parse_nitric_oxide("Supplemental Gases:\n" + SET + "9 ppm\n" + GAS), "")
        self.assertIsNone(parse_nitric_oxide("Vent Mode: Nitric Oxide\n" + SET + "9 ppm"))

    def test_missing_stale_and_excluded_results(self):
        for g in ("", LABS.replace("10/10/2026", "10/08/2026"), LABS.replace("10/10/2026", "10/11/2026")):
            self.assertIn("No result within 24 h", nitric_oxide_summary(imported(g=g), AT))
        sheet = imported()
        for row in sheet["labs"]["rows"]:
            row["include"] = False
        self.assertNotIn("0.8", nitric_oxide_summary(sheet, AT))

    def test_new_support_replaces_no_and_rejected_import_clears_stale_value(self):
        sheet = imported()
        for source in (block("c", "Invasive Ventilation:\nSupplemental Gases:\nFiO2 (%): 60 %"),
                       block("d", "Non-invasive Ventilation:\nO2 Delivery Method: Room air"),
                       "cccccccc\nInvasive Ventilation:\n" + SAMPLE + "\n"):
            out = import_sections(sheet, source, new_vault()["settings"])
            self.assertNotIn("nitric_oxide_ppm", out.sheet)
        self.assertEqual(import_sections(sheet, block("g", LABS), new_vault()["settings"])
                         .sheet["nitric_oxide_ppm"], "5")

    def test_no_only_persists_in_encrypted_storage_and_batch(self):
        vault = save_sheet_in(new_vault(), imported(g=""))
        key = generate_key()
        loaded = open_vault(seal_vault(vault, key), key)
        self.assertEqual(available_handoffs(loaded, {})["P4102"]["nitric_oxide_ppm"], "5")
        for bad in (True, 2, None, [], "5 ppm", "-4", "0", "5\n2", "nan"):
            with self.assertRaises(ValidationError):
                validate_sheet(dict(vault["rooms"]["P4102"], nitric_oxide_ppm=bad))

    def test_refresh_and_exported_location(self):
        sheet = imported(HISTORY + SAMPLE)
        with display_clock(AT):
            signature = pdf_content_signature(sheet)
            for output in (handoff_text(sheet), handoff_html(sheet), handoffs_html([sheet], printed_at=AT),
                           pdf_text(handoff_pdf(sheet)), pdf_text(handoffs_pdf([sheet], printed_at=AT))):
                text = " ".join(unescape(re.sub(r"<[^>]*>", "", output)).split())
                self.assertEqual(text.count("Methemoglobin:"), 1)
                self.assertIn("Nitric Oxide Therapy: NO @ 5 ppm Methemoglobin: 0.8 % (H)", text)
        with display_clock(AT + timedelta(hours=25)):
            self.assertNotEqual(signature, pdf_content_signature(sheet))
            self.assertNotIn("0.8 %", handoff_text(sheet))
