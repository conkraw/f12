"""Synthetic recorded-screening and active-therapy face-page regressions."""
from copy import deepcopy
from datetime import datetime
import unittest

from active_orders import parse_active_orders
from face_page_screening import face_screening
from lab_windows import EASTERN, display_clock
from labs import empty_labs, parse_labs
from viral import empty_viral_panel, parse_viral_panel


NOW = datetime(2026, 12, 7, 9, 0, tzinfo=EASTERN)


def sheet():
    return {"labs": empty_labs(), "viral_panel": empty_viral_panel(), "import_warnings": {}}


def labs(*rows):
    result = parse_labs("LABS:\nComponent\tValue\tDate\n" + "\n".join("\t".join(row) for row in rows))
    if result.error:
        raise AssertionError(result.error)
    return result.data


def viral(*rows):
    result = parse_viral_panel("Respiratory Viral Panel:\nComponent\tValue\tDate\n" + "\n".join("\t".join(row) for row in rows))
    if result.error:
        raise AssertionError(result.error)
    return result.data


def active_therapy(*kinds):
    lines = ["Active Orders:"]
    if not kinds:
        lines.append("No active orders")
    for kind in kinds:
        lines.extend([kind, "  " + kind + " eval and treat", "    Frequency: Once",
                      "    Number of Occurrences: 1 occurrence"])
    result = parse_active_orders("\n".join(lines))
    if result.error:
        raise AssertionError(result.error)
    return result.data


class FacePageScreeningTests(unittest.TestCase):
    def test_missing_results_and_orders_are_distinct(self):
        self.assertEqual(face_screening(sheet(), NOW), {"mrsa_screen": "-", "rvp": "-", "pt_ot": "?"})
        self.assertEqual(face_screening({}, NOW), {"mrsa_screen": "-", "rvp": "-", "pt_ot": "?"})

    def test_complete_output_and_source_immutability(self):
        source = sheet()
        source["labs"] = labs(("MRSADNA", "Not Detected", "12/07/2026 0700"))
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/07/2026 0700"),
                                      ("HUMRHINENRNA", "Detected", "12/07/2026 0700"))
        source["active_orders"] = active_therapy("PT", "OT")
        before = deepcopy(source)
        self.assertEqual(face_screening(source, NOW), {"mrsa_screen": "Neg", "rvp": "RSV, Rhino/entero", "pt_ot": "PT/OT"})
        self.assertEqual(source, before)

    def test_mrsa_binary_labels_require_explicit_results(self):
        for value, expected in [("Not Detected", "Neg"), ("Negative", "Neg"), ("No MRSA isolated", "Neg"),
                                ("MRSA DNA: Negative", "Neg"), ("Detected (A)", "Pos"),
                                ("Positive", "Pos"), ("MRSA DNA detected", "Pos"),
                                ("Possible MRSA", "?"), ("See comment", "?")]:
            with self.subTest(value=value):
                source = sheet()
                source["labs"] = labs(("MRSADNA", value, "12/07/2026 0700"))
                self.assertEqual(face_screening(source, NOW)["mrsa_screen"], expected)

    def test_mrsa_latest_code_and_time_win_without_carrying_old_positive(self):
        source = sheet()
        source["labs"] = labs(("MRSADNA", "Detected", "12/06/2026 2300"),
                              ("MRSANPADM", "Not Detected", "12/07/2026 0700"),
                              ("MRSADNA", "Detected", "12/07/2026 0500"))
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "Neg")
        source["labs"]["rows"].reverse()
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "Neg")

    def test_mrsa_selects_latest_included_eligible_screen(self):
        source = sheet()
        source["labs"] = labs(("MRSADNA", "Detected", "12/06/2026"),
                              ("MRSANPADM", "Not Detected", "12/07/2026 0800"),
                              ("MRSADNA", "Not Detected", "12/08/2026"))
        source["labs"]["rows"][1]["include"] = False
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "Pos")
        source["labs"]["rows"][0]["include"] = False
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "-")

    def test_mrsa_unordered_conflicting_latest_results_are_unknown(self):
        for first_date, second_date in [("12/07/2026", "12/07/2026"),
                                        ("12/07/2026", "12/07/2026 0700"),
                                        ("12/07/2026 0700", "12/07/2026 0700")]:
            with self.subTest(first_date=first_date, second_date=second_date):
                source = sheet()
                source["labs"] = labs(("MRSADNA", "Detected", first_date),
                                      ("MRSANPADM", "Not Detected", second_date))
                self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "?")

    def test_mrsa_same_day_equivalent_results_are_not_conflicts(self):
        source = sheet()
        source["labs"] = labs(("MRSADNA", "Not Detected", "12/07/2026"),
                              ("MRSANPADM", "Negative", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "Neg")

    def test_mrsa_nonbinary_result_replaces_older_binary_result(self):
        for value, expected in [("Pending", "Pending"), ("In process", "Pending"),
                                ("Indeterminate", "Indet"), ("Invalid", "Invalid"),
                                ("Canceled", "Cancelled"), ("Not performed", "Not done")]:
            with self.subTest(value=value):
                source = sheet()
                source["labs"] = labs(("MRSADNA", "Detected", "12/06/2026"),
                                      ("MRSADNA", value, "12/07/2026"))
                self.assertEqual(face_screening(source, NOW)["mrsa_screen"], expected)

    def test_mrsa_failed_source_does_not_use_retained_screen(self):
        source = sheet()
        source["labs"] = labs(("MRSADNA", "Not Detected", "12/07/2026"))
        source["import_warnings"]["g"] = [{"action": "not_updated"}]
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "?")
        source["import_warnings"].clear()
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "Neg")

    def test_mrsa_requires_screen_component_not_culture_or_order(self):
        source = sheet()
        source["labs"] = labs(("Staphylococcus aureus", "Detected", "12/07/2026"))
        source["cultures"] = {"rows": [{"organism": "MRSA"}]}
        source["active_orders"] = {"schema": 1, "rows": [{"category": "lab", "name": "MRSA surveillance",
                                    "frequency": "Once", "duration": "1 occurrence"}], "capd_ordered": False}
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "-")

    def test_rvp_compacts_known_agents_and_keeps_unknown_names_literal(self):
        source = sheet()
        source["viral_panel"] = viral(("FLUAVIRUSRNA", "Detected (A)", "12/07/2026"),
                                      ("ADENOVIRDNA", "Positive", "12/07/2026"),
                                      ("SARSRNA", "Detected", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Flu A, Adeno, SARSRNA")

    def test_rvp_preserves_user_edited_agent_name(self):
        source = sheet()
        source["viral_panel"] = viral(("HUMRHINENRNA", "Detected", "12/07/2026"))
        source["viral_panel"]["rows"][0]["name"] = "Combined viral target"
        self.assertEqual(face_screening(source, NOW)["rvp"], "Combined viral target")

    def test_rvp_latest_cohort_does_not_merge_old_positive_targets(self):
        source = sheet()
        source["viral_panel"] = viral(("HUMRHINENRNA", "Detected", "12/06/2026"),
                                      ("RESPSYNVRNA", "Detected", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "RSV")

    def test_rvp_latest_timed_cohort_within_day_wins(self):
        source = sheet()
        source["viral_panel"] = viral(("HUMRHINENRNA", "Detected", "12/07/2026 0500"),
                                      ("RVP", "Negative", "12/07/2026 0700"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")

    def test_rvp_new_reported_negative_does_not_preserve_old_positive(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/06/2026"),
                                      ("RESPSYNVRNA", "Not Detected", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")

    def test_rvp_all_reported_component_negatives_display_neg(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Not Detected", "12/07/2026"),
                                      ("HUMRHINENRNA", "Negative", "12/07/2026"),
                                      ("FLUAVIRUSRNA", "Not Detected", "12/07/2026"))
        before = deepcopy(source)
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")
        self.assertEqual(source, before)

    def test_rvp_negative_cohort_does_not_require_a_fixed_assay_roster(self):
        source = sheet()
        source["viral_panel"] = viral(("FLUBVIRUSRNA", "Negative", "12/07/2026 0700"),
                                      ("SARSRNA", "Not Detected", "12/07/2026 0700"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")
        self.assertEqual(source["viral_panel"]["rows"][1]["name"], "SARSRNA")

    def test_rvp_excluded_current_result_cannot_create_negative_summary(self):
        for component in ("ADENOVIRDNA", "RVP"):
            for value in ("Negative", "Detected", "Pending"):
                with self.subTest(component=component, value=value):
                    source = sheet()
                    source["viral_panel"] = viral((component, "Negative", "12/07/2026"),
                                                  ("RESPSYNVRNA", value, "12/07/2026"))
                    source["viral_panel"]["rows"][1]["include"] = False
                    self.assertEqual(face_screening(source, NOW)["rvp"], "?")

    def test_rvp_excluded_older_result_does_not_block_current_reported_negatives(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/06/2026"),
                                      ("ADENOVIRDNA", "Not Detected", "12/07/2026"))
        source["viral_panel"]["rows"][0]["include"] = False
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")

    def test_rvp_negative_component_with_unresolved_result_stays_nonnegative(self):
        for value, expected in (("Pending", "Pending"), ("Indeterminate", "Indet"), ("See comment", "?")):
            with self.subTest(value=value):
                source = sheet()
                source["viral_panel"] = viral(("ADENOVIRDNA", "Negative", "12/07/2026"),
                                              ("RESPSYNVRNA", value, "12/07/2026"))
                self.assertEqual(face_screening(source, NOW)["rvp"], expected)

    def test_rvp_no_results_report_is_missing_not_negative(self):
        source = sheet()
        parsed = parse_viral_panel('Respiratory Viral Panel:\nNo results found for: "SYNTHETIC_TARGET"')
        self.assertFalse(parsed.error)
        source["viral_panel"] = parsed.data
        self.assertEqual(face_screening(source, NOW)["rvp"], "-")

    def test_rvp_explicit_negative_panel_can_be_displayed(self):
        for name in ("RVP", "Respiratory Viral Panel", "Rapid Viral Panel"):
            with self.subTest(name=name):
                source = sheet()
                source["viral_panel"] = viral((name, "Negative", "12/07/2026"))
                self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")

    def test_rvp_summary_negative_conflict_is_unknown(self):
        for result in ("Detected", "Pending"):
            source = sheet()
            source["viral_panel"] = viral(("RVP", "Negative", "12/07/2026"),
                                          ("RESPSYNVRNA", result, "12/07/2026"))
            self.assertEqual(face_screening(source, NOW)["rvp"], "?")

    def test_rvp_excluding_latest_result_does_not_revive_old_positive(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/06/2026"),
                                      ("RVP", "Negative", "12/07/2026"))
        source["viral_panel"]["rows"][1]["include"] = False
        self.assertEqual(face_screening(source, NOW)["rvp"], "-")

    def test_rvp_excludes_future_results_using_shared_clock(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/07/2026 0700"),
                                      ("RVP", "Negative", "12/08/2026"))
        with display_clock(NOW):
            self.assertEqual(face_screening(source)["rvp"], "RSV")

    def test_rvp_mixed_timed_and_untimed_same_day_is_unknown(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/07/2026"),
                                      ("ADENOVIRDNA", "Not Detected", "12/07/2026 0700"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "?")

    def test_rvp_unordered_same_target_conflict_is_unknown(self):
        source = sheet()
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/07/2026"))
        source["viral_panel"]["rows"].extend(viral(("RESPSYNVRNA", "Not Detected", "12/07/2026"))["rows"])
        self.assertEqual(face_screening(source, NOW)["rvp"], "?")

    def test_rvp_pending_and_positive_without_identified_target_are_not_negative(self):
        source = sheet()
        source["viral_panel"] = viral(("RVP", "Pending", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Pending")
        source["viral_panel"] = viral(("RVP", "Positive", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "Pos")
        source["viral_panel"] = viral(("RESPSYNVRNA", "Detected", "12/07/2026"),
                                      ("ADENOVIRDNA", "Pending", "12/07/2026"))
        self.assertEqual(face_screening(source, NOW)["rvp"], "RSV, ?")

    def test_rvp_failed_source_is_unknown_until_retained_data_is_reviewed(self):
        source = sheet()
        source["viral_panel"] = viral(("RVP", "Negative", "12/07/2026"))
        source["import_warnings"]["o"] = [{"action": "not_updated"}]
        self.assertEqual(face_screening(source, NOW)["rvp"], "?")
        source["import_warnings"].clear()
        self.assertEqual(face_screening(source, NOW)["rvp"], "Neg")

    def test_invalid_screening_snapshot_is_unknown(self):
        source = sheet()
        source["labs"] = {"rows": []}
        source["viral_panel"] = None
        self.assertEqual(face_screening(source, NOW)["mrsa_screen"], "?")
        self.assertEqual(face_screening(source, NOW)["rvp"], "?")

    def test_pt_ot_uses_explicit_active_therapy_order_flags(self):
        for kinds, expected in [((), "No"), (("PT",), "PT"), (("OT",), "OT"), (("PT", "OT"), "PT/OT")]:
            with self.subTest(kinds=kinds):
                source = sheet()
                source["active_orders"] = active_therapy(*kinds)
                self.assertEqual(face_screening(source, NOW)["pt_ot"], expected)

    def test_pt_ot_failed_import_stays_unknown_after_acknowledgment(self):
        source = sheet()
        source["active_orders"] = active_therapy("PT", "OT")
        source["import_warnings"]["ah"] = [{"action": "active_orders_hidden"}]
        self.assertEqual(face_screening(source, NOW)["pt_ot"], "?")
        source["active_orders"] = None
        source["import_warnings"].clear()
        self.assertEqual(face_screening(source, NOW)["pt_ot"], "?")

    def test_pt_ot_rejects_invalid_flags(self):
        source = sheet()
        source["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": False, "therapy_orders": ["ST"]}
        self.assertEqual(face_screening(source, NOW)["pt_ot"], "?")

    def test_pt_ot_inactive_order_import_does_not_claim_active_therapy(self):
        for status in ("Held", "On hold", "Discontinued", "Completed"):
            with self.subTest(status=status):
                result = parse_active_orders("Active Orders:\nPT\n  PT eval and treat (" + status + ")\n"
                                             "    Frequency: Once\n    Number of Occurrences: 1 occurrence")
                self.assertTrue(result.error)
                source = sheet()
                source["active_orders"] = result.data
                self.assertEqual(face_screening(source, NOW)["pt_ot"], "?")

    def test_pt_ot_does_not_infer_an_order_from_performed_care_or_notes(self):
        source = sheet()
        source["fields"] = {"Neurologic": "PT and OT evaluated today"}
        self.assertEqual(face_screening(source, NOW)["pt_ot"], "?")
        source["active_orders"] = active_therapy()
        self.assertEqual(face_screening(source, NOW)["pt_ot"], "No")


if __name__ == "__main__":
    unittest.main()
