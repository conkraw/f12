"""Synthetic AH scheduling-instruction recovery without interpreting comment text."""
from copy import deepcopy
from datetime import datetime
import unittest

from active_orders import parse_active_orders
from importing import import_replacement
from lab_windows import EASTERN
from models import new_sheet, new_vault
from safety_cover import safety_cover_rows


NOW = datetime(2026, 12, 8, 9, 0, tzinfo=EASTERN)
LAB_WITH_INSTRUCTIONS = """Active Orders
Lab
    CBC and differential
        Frequency: Daily
        Number of Occurrences: Until discontinued
        Scheduling Instructions:
            SYNTHETIC_COMMENT: collect with the next routine sample.
            Additional instruction text continues here.
"""
THERAPY_ORDERS = """OT
    OT eval and treat
        Frequency: Until therapy completed
        Number of Occurrences: 1 Occurrences
PT
    PT eval and treat
        Frequency: Until therapy completed
        Number of Occurrences: 1 Occurrences
"""


def source(report):
    return "ahahahah\n" + report + "ahahahah\n"


class ActiveOrdersSchedulingTests(unittest.TestCase):
    def test_multiline_scheduling_instructions_allow_following_therapy_and_known_no_cxr(self):
        report = LAB_WITH_INSTRUCTIONS + THERAPY_ORDERS
        parsed = parse_active_orders(report)
        self.assertFalse(parsed.error)
        self.assertEqual(parsed.data["therapy_orders"], ["PT", "OT"])
        self.assertEqual(parsed.data["rows"], [{
            "category": "lab", "name": "CBC and differential", "frequency": "Daily",
            "duration": "Until discontinued",
        }])
        self.assertNotIn("SYNTHETIC_COMMENT", str(parsed.data))
        imported = import_replacement("R9001", source(report), new_vault()["settings"])
        self.assertFalse(imported.errors)
        self.assertIsNotNone(imported.sheet)
        self.assertNotIn("ah", imported.sheet["import_warnings"])
        before = deepcopy(imported.sheet)
        row = safety_cover_rows([imported.sheet], NOW)[0]
        self.assertEqual(row["pt_ot"], "PT/OT")
        self.assertEqual(row["daily_cxr"], "No")
        self.assertEqual(imported.sheet, before)

    def test_instruction_mentions_cannot_manufacture_cxr_or_therapy_orders(self):
        report = LAB_WITH_INSTRUCTIONS.replace(
            "            Additional instruction text continues here.",
            "            XR Chest 1 View Daily\n"
            "            PT eval and treat\n"
            "            OT eval and treat\n"
            "            CXR and therapy mentions are instructions, not orders.",
        )
        parsed = parse_active_orders(report)
        self.assertFalse(parsed.error)
        self.assertEqual(parsed.data.get("therapy_orders", []), [])
        self.assertTrue(all(row["category"] == "lab" for row in parsed.data["rows"]))
        imported = import_replacement("R9001", source(report), new_vault()["settings"])
        self.assertFalse(imported.errors)
        row = safety_cover_rows([imported.sheet], NOW)[0]
        self.assertEqual(row["pt_ot"], "No")
        self.assertEqual(row["daily_cxr"], "No")

    def test_inline_scheduling_text_is_ignored_without_hiding_the_next_order(self):
        report = LAB_WITH_INSTRUCTIONS.replace(
            "Scheduling Instructions:", "Scheduling Instructions: SYNTHETIC_INLINE_COMMENT",
        ) + THERAPY_ORDERS
        parsed = parse_active_orders(report)
        self.assertFalse(parsed.error)
        self.assertEqual(parsed.data["therapy_orders"], ["PT", "OT"])
        self.assertNotIn("SYNTHETIC_INLINE_COMMENT", str(parsed.data))

    def test_missing_schedule_and_inactive_status_still_keep_failed_ah_unknown(self):
        valid = LAB_WITH_INSTRUCTIONS + THERAPY_ORDERS
        malformed = (
            valid.replace("        Frequency: Daily\n", "", 1),
            valid.replace("        Frequency: Daily\n", "        Frequency: Daily\n        Status: Discontinued\n", 1),
        )
        prefix = "aaaaaaaa\nDiagnoses:\n1. Synthetic condition\naaaaaaaa\n"
        for report in malformed:
            with self.subTest(report_kind="missing frequency" if "Frequency: Daily" not in report else "inactive status"):
                parsed = parse_active_orders(report)
                self.assertTrue(parsed.error)
                self.assertIsNone(parsed.data)
                imported = import_replacement("R9001", prefix + source(report), new_vault()["settings"])
                self.assertIsNotNone(imported.sheet)
                self.assertIsNone(imported.sheet["active_orders"])
                self.assertIn("ah", imported.sheet["import_warnings"])
                row = safety_cover_rows([imported.sheet], NOW)[0]
                self.assertEqual(row["pt_ot"], "?")
                self.assertEqual(row["daily_cxr"], "Unknown")

    def test_absent_active_order_source_remains_unknown(self):
        row = safety_cover_rows([new_sheet("R9001")], NOW)[0]
        self.assertEqual(row["pt_ot"], "?")
        self.assertEqual(row["daily_cxr"], "Unknown")


if __name__ == "__main__":
    unittest.main()
