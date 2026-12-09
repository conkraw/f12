"""Synthetic PCA settings through medication blocks and handoff exports."""
from copy import deepcopy
from datetime import datetime
from html import escape, unescape
from io import BytesIO
import json
import re
import unittest

import fitz
from reportlab.pdfgen import canvas

from categories import medication_blocks
from exports import (_draw_sheet, _make_pdf_plan, handoff_html, handoff_pdf,
                     handoff_text, pdf_content_signature)
from importing import import_replacement
from infusions import infusion_entry, render_body_blocks
from lab_windows import EASTERN, display_clock
from medications import format_medication, parse_medications
from models import new_vault, validate_sheet
from pdf_cache import SessionPdfCache, cached_handoffs_pdf


NOW = datetime(2026, 12, 9, 9, 0, tzinfo=EASTERN)
TITLES = {
    "morphine": "morphine 30 mg/30 mL (1 mg/mL) PCA syringe",
    "hydromorphone": "HYDROmorphone (DILAUDID) 10 mg/50 mL (0.2 mg/mL) PCA syringe",
}


def compact(text):
    return re.sub(r"\s+", "", text)


def plain_html(text):
    return unescape(re.sub(r"<[^>]*>", "", text))


def medication_row(name, dose="9 mg/hr", frequency="Continuous"):
    source = "Medications:\n•\t" + "\t".join([name, dose, "Intravenous", frequency, "", "", ""])
    parsed = parse_medications(source)
    assert not parsed.error
    return parsed.rows[0]


def pca_sheet(drug="morphine", settings=("1.2 mg", "10 Minutes", "0.8 mg/hr"), title=None,
              *, last_admin="", last_rate=""):
    title = title or TITLES[drug]
    table = "•\t" + "\t".join([title, "9 mg/hr", "Intravenous", "Continuous", "", last_rate, last_admin])
    report = ("Active Orders\nMedications\n    " + title + "\n"
              "        Frequency: Continuous\n        Number of Occurrences: Until discontinued\n")
    for current in ("morphine", "hydromorphone"):
        report += current.upper() + " PCA:\n"
        if current == drug and settings is not None:
            suffix = current.title()
            report += ("Patient Bolus Dose (mg) " + suffix + ": " + settings[0] + "\n"
                       "Lockout Interval (min) " + suffix + ": " + settings[1] + "\n"
                       "Basal Rate (mg/hr) " + suffix + ": " + settings[2] + "\n")
    source = "bbbbbbbb\nMedications:\n" + table + "\nbbbbbbbb\nahahahah\n" + report + "ahahahah\n"
    configuration = new_vault()["settings"]
    configuration["medication_mappings"] = [
        {"name": current, "match": "prefix", "destination": "Neurologic"}
        for current in ("morphine", "hydromorphone")
    ]
    imported = import_replacement("R9001", source, configuration)
    assert not imported.errors, imported.errors
    assert imported.sheet is not None
    return imported.sheet


def pdf_text(payload):
    with fitz.open(stream=payload, filetype="pdf") as document:
        return "\n".join(page.get_text() for page in document)


def pdf_lines(payload):
    with fitz.open(stream=payload, filetype="pdf") as document:
        return ["".join(span["text"] for span in line["spans"]).strip()
                for page in document for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])]


class PcaPrintTests(unittest.TestCase):
    def test_imported_morphine_settings_render_only_three_detail_lines_in_all_formats(self):
        sheet = pca_sheet(last_admin="6 mg/hr at 12/09/2026 0830", last_rate="7 mL/hr at 12/09/2026 0830")
        before = deepcopy(sheet)
        row = sheet["medications"][0]
        details = ["Dose: 1.2 mg", "Lockout Interval: 10 min", "Basal Rate: 0.8 mg/hr"]
        expected = "\n".join([TITLES["morphine"], *details])
        self.assertEqual(infusion_entry(row, sheet=sheet), expected)
        self.assertEqual(format_medication(row, sheet), expected)
        blocks = medication_blocks("Neurologic", "", sheet["medications"], sheet)
        self.assertIn(expected, render_body_blocks(blocks))
        text = handoff_text(sheet, NOW)
        html = handoff_html(sheet, NOW)
        pdf = handoff_pdf(sheet, NOW)
        for output in (text, plain_html(html), pdf_text(pdf)):
            self.assertIn(compact(expected), compact(output))
            self.assertNotIn("9 mg/hr", output)
            self.assertNotIn("6 mg/hr", output)
            self.assertNotIn("7 mL/hr", output)
            self.assertNotIn("Recorded rate:", output)
            self.assertNotIn("Intravenous | Continuous", output)
            for detail in details:
                self.assertEqual(compact(output).count(compact(detail)), 1)
        lines = pdf_lines(pdf)
        for detail in details:
            self.assertIn(detail, lines)
        self.assertEqual(sheet, before)
        self.assertNotIn("_pca_lines", json.dumps(sheet))
        validate_sheet(sheet)

    def test_hydromorphone_zero_basal_keeps_concentration_and_zero(self):
        sheet = pca_sheet("hydromorphone", ("0.2 mg", "12 Minutes", "0 mg/hr"))
        expected = "\n".join([TITLES["hydromorphone"], "Dose: 0.2 mg",
                              "Lockout Interval: 12 min", "Basal Rate: 0 mg/hr"])
        self.assertEqual(format_medication(sheet["medications"][0], sheet), expected)
        for output in (handoff_text(sheet, NOW), plain_html(handoff_html(sheet, NOW)), pdf_text(handoff_pdf(sheet, NOW))):
            self.assertIn(compact(expected), compact(output))
            self.assertNotIn("Basal Rate: UNK", output)

    def test_blank_hydromorphone_settings_do_not_borrow_morphine_values(self):
        sheet = pca_sheet()
        hydromorphone = medication_row(TITLES["hydromorphone"])
        hydromorphone["section"] = "Neurologic"
        sheet["medications"].append(hydromorphone)
        expected = TITLES["hydromorphone"] + "\nDose: UNK\nLockout Interval: UNK\nBasal Rate: UNK"
        self.assertEqual(format_medication(hydromorphone, sheet), expected)
        for output in (handoff_text(sheet, NOW), plain_html(handoff_html(sheet, NOW)), pdf_text(handoff_pdf(sheet, NOW))):
            self.assertIn(compact(expected), compact(output))

    def test_manual_other_medication_mode_still_uses_pca_settings(self):
        sheet = pca_sheet()
        sheet["medications"][0]["infusion_mode"] = "other"
        before = deepcopy(sheet)
        blocks = medication_blocks("Neurologic", "", sheet["medications"], sheet)
        emitted = [(kind, row) for kind, row in blocks if kind == "medication"]
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0][1]["_pca_lines"], ["Dose: 1.2 mg", "Lockout Interval: 10 min", "Basal Rate: 0.8 mg/hr"])
        for output in (handoff_text(sheet, NOW), plain_html(handoff_html(sheet, NOW)), pdf_text(handoff_pdf(sheet, NOW))):
            self.assertIn("LockoutInterval:10min", compact(output))
            self.assertNotIn("9 mg/hr", output)
        self.assertEqual(sheet, before)

    def test_compact_other_medications_pdf_keeps_pca_detail_lines_separate(self):
        for section in ("Other Medications", "Labs"):
            with self.subTest(section=section):
                sheet = pca_sheet()
                row = sheet["medications"][0]
                row.update(section=section, infusion_mode="other", group_mode="other", gi_mode="other")
                row.pop("category_path", None)
                output = BytesIO()
                document = canvas.Canvas(output, pagesize=(792, 612))
                with display_clock(NOW):
                    plan = _make_pdf_plan(sheet, 792, 8, tight=True, compact_secondary=True)
                    _draw_sheet(document, sheet, 792, 612, plan=plan)
                document.save()
                lines = pdf_lines(output.getvalue())
                for detail in ("Dose: 1.2 mg", "Lockout Interval: 10 min", "Basal Rate: 0.8 mg/hr"):
                    self.assertIn(detail, lines)

    def test_custom_text_is_authoritative_and_html_is_escaped(self):
        sheet = pca_sheet(last_admin="Stopped at 12/09/2026 0830")
        row = sheet["medications"][0]
        custom = "Synthetic PCA <review> & exact wording"
        row["custom_text"] = custom
        self.assertEqual(format_medication(row, sheet), custom)
        self.assertEqual(infusion_entry(row, sheet=sheet), custom)
        self.assertEqual(infusion_entry(row, True, sheet=sheet), "<b>" + escape(custom) + "</b>")
        html = handoff_html(sheet, NOW)
        self.assertIn(escape(custom), html)
        self.assertNotIn("<review>", html)
        self.assertNotIn("Lockout Interval:", plain_html(html))
        self.assertNotIn("Last Admin: Stopped", plain_html(html))
        self.assertNotIn("Basal Rate:", pdf_text(handoff_pdf(sheet, NOW)))
        tagged = pca_sheet(title="morphine 30 mg/30 mL (1 mg/mL) PCA syringe <synthetic> & label")
        html = handoff_html(tagged, NOW)
        self.assertIn("&lt;synthetic&gt; &amp; label", html)
        self.assertNotIn("<synthetic>", html)

    def test_nonrunning_status_and_time_survive_pca_rendering_without_old_rates(self):
        details = ["Dose: 1.2 mg", "Lockout Interval: 10 min", "Basal Rate: 0.8 mg/hr"]
        for status in ("Stopped", "Paused", "Held", "Not given", "Not administered", "Discontinued"):
            with self.subTest(status=status):
                sheet = pca_sheet(last_admin=status + " at 12/09/2026 0830",
                                  last_rate="7 mL/hr at 12/09/2026 0830")
                row = sheet["medications"][0]
                status_text = "Last Admin: " + status + " [12/09/2026 0830]"
                expected = "\n".join([TITLES["morphine"] + " | " + status_text, *details])
                self.assertEqual(infusion_entry(row, sheet=sheet), expected)
                self.assertEqual(plain_html(infusion_entry(row, True, sheet=sheet)), expected)
                self.assertEqual(format_medication(row, sheet), expected)
                for mode in ("auto", "other"):
                    row["infusion_mode"] = mode
                    before = deepcopy(sheet)
                    for output in (handoff_text(sheet, NOW), plain_html(handoff_html(sheet, NOW)),
                                   pdf_text(handoff_pdf(sheet, NOW))):
                        self.assertIn(compact(expected), compact(output))
                        self.assertEqual(compact(output).count(compact(status_text)), 1)
                        self.assertNotIn("7 mL/hr", output)
                        self.assertNotIn("9 mg/hr", output)
                        self.assertNotIn("Last Admin rate", output)
                        for detail in details:
                            self.assertEqual(compact(output).count(compact(detail)), 1)
                    self.assertEqual(sheet, before)

    def test_non_pca_scheduled_prn_and_infusion_output_stays_exact(self):
        examples = (
            ("morphine injection 2 mg/mL", "1 mg", "q4h", "morphine 1 mg | IV | Q4H"),
            ("HYDROmorphone (DILAUDID) injection 2 mg/mL", "0.2 mg", "q2h PRN", "HYDROmorphone 0.2 mg | IV | Q2H PRN"),
            ("Synthetic continuous agent 20 mg/20 mL infusion", "2 mg/hr", "Continuous",
             "Synthetic continuous agent 20 mg/20 mL infusion | Dose: 2 mg/hr | Intravenous | Continuous"),
        )
        for name, dose, frequency, expected in examples:
            with self.subTest(name=name):
                row = medication_row(name, dose, frequency)
                self.assertEqual(format_medication(row), expected)
                self.assertEqual(infusion_entry(row), name + "\nDose: " + dose + "\nIntravenous | " + frequency)
                self.assertNotIn("Lockout Interval:", expected)

    def test_settings_change_updates_cached_pdf_without_mutating_medication_source(self):
        original = pca_sheet()
        before = deepcopy(original)
        cache = SessionPdfCache()
        first = cached_handoffs_pdf([original], cache, NOW)
        changed = deepcopy(original)
        changed["active_orders"]["pca_settings"][0]["dose"] = "1.4 mg"
        validate_sheet(changed)
        self.assertNotEqual(pdf_content_signature(original, NOW), pdf_content_signature(changed, NOW))
        second = cached_handoffs_pdf([changed], cache, NOW)
        self.assertIn("Dose:1.2mg", compact(pdf_text(first)))
        self.assertIn("Dose:1.4mg", compact(pdf_text(second)))
        self.assertNotIn("Dose:1.2mg", compact(pdf_text(second)))
        # The cache stamps the print footer after the body, so PDF drawing order
        # differs while the visible lines and their occurrence counts are equal.
        self.assertCountEqual(pdf_lines(second), pdf_lines(handoff_pdf(changed, NOW)))
        self.assertEqual(cache.stats["builds"], 2)
        self.assertEqual(original, before)
        self.assertEqual(changed["medications"], original["medications"])


if __name__ == "__main__":
    unittest.main()
