"""Synthetic PCA snapshot persistence and replacement checks."""
from copy import deepcopy
import json
import unittest

from importing import import_replacement, import_sections
from models import new_vault, save_sheet_in, validate_sheet, validate_vault
from pca import pca_display_lines


NAME = "morphine 50 mg/50 mL (1 mg/mL) PCA syringe"
SETTINGS = new_vault()["settings"]


def medication_block():
    fields = (NAME, "", "Intravenous", "Continuous", "PRIVATE_PROVIDER_SENTINEL", "", "")
    return "bbbbbbbb\nMedications:\n" + "\t".join(fields) + "\nbbbbbbbb"


def orders_block(*, basal="2.045 mg/hr", lockout="15 Minutes", include_settings=True):
    report = """Active Orders
Imaging
    XR chest 1 view
        Frequency: Daily
        Number of Occurrences: Until Specified
Nursing
    Cornell Assessment of Pediatric Delirium
        Frequency: Until discontinued
        Number of Occurrences: Until Specified
Medications
    """ + NAME + """
        Frequency: Continuous
        Route: Intravenous
"""
    if include_settings:
        report += ("\nMORPHINE PCA:\n"
                   "Patient Bolus Dose (mg) Morphine: 1.5 mg\n"
                   "Lockout Interval (min) Morphine: " + lockout + "\n"
                   "Basal Rate (mg/hr) Morphine: " + basal + "\n"
                   "\nHYDROMORPHONE PCA:\n")
    return "ahahahah\n" + report + "ahahahah"


def imported():
    result = import_replacement("R9001", medication_block() + "\n" + orders_block(), SETTINGS)
    if result.errors or result.sheet is None:
        raise AssertionError(result.errors)
    return result.sheet


class PcaImportTests(unittest.TestCase):
    def test_pca_settings_survive_saved_vault_json_round_trip(self):
        sheet = imported()
        before = deepcopy(sheet)
        vault = save_sheet_in(new_vault(), sheet)
        restored = json.loads(json.dumps(vault))
        validate_vault(restored)
        saved = restored["rooms"]["R9001"]
        self.assertEqual(pca_display_lines(saved["medications"][0], saved), [
            "Dose: 1.5 mg", "Lockout Interval: 15 min", "Basal Rate: 2.045 mg/hr",
        ])
        self.assertEqual(saved["active_orders"]["pca_settings"][0]["order_name"], NAME)
        self.assertNotIn("PRIVATE_PROVIDER_SENTINEL", json.dumps(restored))
        self.assertTrue(all(not key.startswith("_pca") for med in saved["medications"] for key in med))
        self.assertEqual(sheet, before)

    def test_new_medication_block_without_ah_clears_only_prior_pca_settings(self):
        sheet = imported()
        before = deepcopy(sheet)
        expected = deepcopy(sheet["active_orders"])
        expected.pop("pca_settings")
        result = import_sections(sheet, medication_block(), SETTINGS)
        self.assertFalse(result.errors)
        self.assertEqual(result.sheet["active_orders"], expected)
        self.assertTrue(result.sheet["active_orders"]["capd_ordered"])
        self.assertEqual(pca_display_lines(result.sheet["medications"][0], result.sheet), [
            "Dose: UNK", "Lockout Interval: UNK", "Basal Rate: UNK",
        ])
        self.assertEqual(sheet, before)

    def test_unrelated_partial_import_preserves_recorded_pca_settings(self):
        sheet = imported()
        result = import_sections(sheet, "yyyyyyyy\nCAPD: 4\nyyyyyyyy", SETTINGS)
        self.assertFalse(result.errors)
        self.assertEqual(result.sheet["active_orders"], sheet["active_orders"])

    def test_new_ah_without_pca_settings_does_not_reuse_old_values(self):
        sheet = imported()
        result = import_sections(sheet, orders_block(include_settings=False), SETTINGS)
        self.assertFalse(result.errors)
        self.assertFalse(result.sheet["active_orders"].get("pca_settings"))
        self.assertEqual(pca_display_lines(result.sheet["medications"][0], result.sheet), [
            "Dose: UNK", "Lockout Interval: UNK", "Basal Rate: UNK",
        ])
        validate_sheet(result.sheet)

    def test_failed_ah_clears_settings_and_keeps_unknown_visible(self):
        sheet = imported()
        broken = orders_block().replace("        Frequency: Daily\n", "", 1)
        result = import_sections(sheet, broken, SETTINGS)
        self.assertTrue(result.errors)
        self.assertIsNone(result.sheet["active_orders"])
        self.assertIn("ah", result.sheet["import_warnings"])
        self.assertEqual(pca_display_lines(result.sheet["medications"][0], result.sheet), [
            "Dose: UNK", "Lockout Interval: UNK", "Basal Rate: UNK",
        ])

    def test_settings_only_refresh_preserves_medication_and_replaces_settings(self):
        sheet = imported()
        result = import_sections(sheet, orders_block(basal="0 mg/hr", lockout="10 Minutes"), SETTINGS)
        self.assertFalse(result.errors)
        self.assertEqual(result.sheet["medications"], sheet["medications"])
        self.assertEqual(pca_display_lines(result.sheet["medications"][0], result.sheet), [
            "Dose: 1.5 mg", "Lockout Interval: 10 min", "Basal Rate: 0 mg/hr",
        ])

    def test_full_replacement_without_ah_does_not_retain_pca_settings(self):
        previous = imported()
        result = import_replacement("R9001", medication_block(), SETTINGS)
        self.assertFalse(result.errors)
        self.assertNotEqual(result.sheet["id"], previous["id"])
        self.assertIsNone(result.sheet.get("active_orders"))
        self.assertEqual(pca_display_lines(result.sheet["medications"][0], result.sheet), [
            "Dose: UNK", "Lockout Interval: UNK", "Basal Rate: UNK",
        ])


if __name__ == "__main__":
    unittest.main()
