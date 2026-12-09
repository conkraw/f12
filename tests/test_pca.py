"""Synthetic tests for explicit PCA settings, source binding, and saved shape."""
from copy import deepcopy
import unittest

from active_orders import parse_active_orders, validate_active_orders
from pca import pca_display_lines, pca_drug, validate_pca_settings


MORPHINE = "morphine 30 mg/30 mL (1 mg/mL) PCA syringe"
HYDROMORPHONE = "HYDROmorphone 8 mg/40 mL (0.2 mg/mL) PCA syringe"
UNKNOWN_LINES = ["Dose: UNK", "Lockout Interval: UNK", "Basal Rate: UNK"]


def medication(name=MORPHINE, *, identifier="1", **changes):
    row = {
        "id": identifier * 32, "name": name, "dose": "", "route": "Intravenous",
        "frequency": "Continuous", "last_rate": "", "rate_time": "",
        "section": "Neurologic", "custom_text": "", "include": True,
        "warnings": [], "hidden": False,
    }
    row.update(changes)
    return row


def footer(drug="morphine", *, dose="1.2 mg", lockout="10 Minutes", basal="0.8 mg/hr"):
    title = drug.capitalize()
    return (f"\n{drug.upper()} PCA:\n"
            f"Patient Bolus Dose (mg) {title}: {dose}\n"
            f"Lockout Interval (min) {title}: {lockout}\n"
            f"Basal Rate (mg/hr) {title}: {basal}\n")


def report(names=(MORPHINE,), *, tail=None, extra="", fields="  Frequency: Continuous\n"):
    text = "Active Orders\n" + extra
    if names:
        text += "Medications\n" + "".join(" " + name + "\n" + fields for name in names)
    return text + (footer() if tail is None else tail)


def parsed(text):
    result = parse_active_orders(text)
    if result.error:
        raise AssertionError(result.error)
    return result.data


def sheet_for(rows=None, *, data=None):
    return {"medications": rows or [medication()], "import_warnings": {},
            "active_orders": parsed(report()) if data is None else data}


class PcaRecognitionTests(unittest.TestCase):
    def test_only_named_morphine_and_hydromorphone_pca_products_match(self):
        for name, expected in ((MORPHINE, "morphine"), (HYDROMORPHONE, "hydromorphone"),
                               ("And: " + MORPHINE, "morphine"),
                               ("[Held by provider] " + HYDROMORPHONE, "hydromorphone"),
                               ("Followed by: " + MORPHINE, "morphine")):
            with self.subTest(name=name):
                self.assertEqual(pca_drug(name), expected)
        for name in ("morphine injection 2 mg", "hydromorphone infusion", "fentaNYL PCA syringe",
                     "PCA instructions for morphine", "morphine PCA clinician bolus",
                     "morphine PCA loading dose", "hydromorphone PCA rescue dose",
                     "morphine or hydromorphone PCA", "morphine PCAP syringe", "", None):
            with self.subTest(name=name):
                self.assertEqual(pca_drug(name), "")

    def test_non_pca_has_no_special_display(self):
        for name in ("morphine injection 2 mg", "hydromorphone injection 1 mg", "fentaNYL PCA"):
            with self.subTest(name=name):
                self.assertEqual(pca_display_lines(medication(name), sheet_for()), [])


class PcaParseTests(unittest.TestCase):
    def test_explicit_values_preserve_title_and_precision(self):
        data = parsed(report(tail=footer(dose="1.20 mg", basal="0.805 mg/hr")))
        self.assertEqual(data["pca_settings"], [{
            "drug": "morphine", "order_name": MORPHINE, "dose": "1.20 mg",
            "lockout_interval": "10 min", "basal_rate": "0.805 mg/hr",
        }])
        validate_active_orders(data)

    def test_both_drugs_stay_separate(self):
        data = parsed(report((MORPHINE, HYDROMORPHONE), tail=footer() + footer(
            "hydromorphone", dose="0.2 mg", lockout="12 min", basal="0 mg/hr")))
        self.assertEqual([row["drug"] for row in data["pca_settings"]], ["morphine", "hydromorphone"])
        self.assertEqual(data["pca_settings"][1], {
            "drug": "hydromorphone", "order_name": HYDROMORPHONE, "dose": "0.2 mg",
            "lockout_interval": "12 min", "basal_rate": "0 mg/hr",
        })

    def test_explicit_zeros_are_values(self):
        data = parsed(report(tail=footer(dose="0 mg", lockout="0 Minutes", basal="0.000 mg/hr")))
        self.assertEqual(data["pca_settings"][0]["dose"], "0 mg")
        self.assertEqual(data["pca_settings"][0]["lockout_interval"], "0 min")
        self.assertEqual(data["pca_settings"][0]["basal_rate"], "0.000 mg/hr")

    def test_explicit_label_units_supply_units_for_bare_values(self):
        data = parsed(report(tail=footer(dose=".2", lockout="12", basal="0.80")))
        self.assertEqual(data["pca_settings"][0]["dose"], ".2 mg")
        self.assertEqual(data["pca_settings"][0]["lockout_interval"], "12 min")
        self.assertEqual(data["pca_settings"][0]["basal_rate"], "0.80 mg/hr")

    def test_only_unit_spelling_is_normalized(self):
        data = parsed(report(tail=footer(dose="1.200 milligrams", lockout="10 MINS", basal="0.800 MG / H")))
        self.assertEqual(data["pca_settings"][0]["dose"], "1.200 mg")
        self.assertEqual(data["pca_settings"][0]["lockout_interval"], "10 min")
        self.assertEqual(data["pca_settings"][0]["basal_rate"], "0.800 mg/hr")

    def test_blank_heading_does_not_create_an_entry(self):
        for tail in ("", "\nMORPHINE PCA:\n", "\nMORPHINE PCA:\n\nHYDROMORPHONE PCA:\n"):
            with self.subTest(tail=tail):
                self.assertNotIn("pca_settings", parsed(report(tail=tail)))

    def test_blank_other_drug_heading_does_not_create_an_entry(self):
        data = parsed(report((MORPHINE, HYDROMORPHONE), tail=footer() + "\nHYDROMORPHONE PCA:\n"))
        self.assertEqual(len(data["pca_settings"]), 1)
        self.assertEqual(data["pca_settings"][0]["drug"], "morphine")

    def test_missing_and_blank_fields_remain_unknown(self):
        for tail in ("\nMORPHINE PCA:\nBasal Rate (mg/hr) Morphine: 0 mg/hr\n",
                     footer(dose="", lockout="", basal="0 mg/hr")):
            with self.subTest(tail=tail):
                row = parsed(report(tail=tail))["pca_settings"][0]
                self.assertEqual(row["dose"], "UNK")
                self.assertEqual(row["lockout_interval"], "UNK")
                self.assertEqual(row["basal_rate"], "0 mg/hr")

    def test_invalid_values_do_not_become_partial_or_converted_values(self):
        for value in ("-1 mg", "1-2 mg", "1.2 mcg", "1.2 mg/kg", "1 mg/mL", "1 mg or 2 mg",
                      "1e2 mg", "1,2 mg", "see comments", "1 mg then 2 mg"):
            with self.subTest(value=value):
                row = parsed(report(tail=footer(dose=value)))["pca_settings"][0]
                self.assertEqual(row["dose"], "UNK")
                self.assertEqual(row["basal_rate"], "0.8 mg/hr")
        for key, value in (("lockout", "10 seconds"), ("lockout", "10-15 min"),
                           ("basal", "0.8 mg/kg/hr"), ("basal", "0.8 mL/hr")):
            with self.subTest(key=key, value=value):
                row = parsed(report(tail=footer(**{key: value})))["pca_settings"][0]
                self.assertEqual(row["lockout_interval" if key == "lockout" else "basal_rate"], "UNK")

    def test_conflicting_duplicate_field_is_unknown_without_discarding_other_settings(self):
        tail = footer() + "Patient Bolus Dose (mg) Morphine: 2.4 mg\n"
        row = parsed(report(tail=tail))["pca_settings"][0]
        self.assertEqual(row["dose"], "UNK")
        self.assertEqual(row["lockout_interval"], "10 min")
        self.assertEqual(row["basal_rate"], "0.8 mg/hr")

    def test_equivalent_duplicate_value_keeps_first_recorded_precision(self):
        tail = footer(dose="1.20 mg") + "Patient Bolus Dose (mg) Morphine: 1.2 milligrams\n"
        self.assertEqual(parsed(report(tail=tail))["pca_settings"][0]["dose"], "1.20 mg")

    def test_duplicate_sections_are_not_merged_or_assumed_latest(self):
        tail = "\nMORPHINE PCA:\nPatient Bolus Dose (mg) Morphine: 1.2 mg\n"
        tail += "\nMORPHINE PCA:\nBasal Rate (mg/hr) Morphine: 0.8 mg/hr\n"
        row = parsed(report(tail=tail))["pca_settings"][0]
        self.assertEqual((row["dose"], row["lockout_interval"], row["basal_rate"]), ("UNK", "UNK", "UNK"))

    def test_mismatched_drug_label_does_not_assign_to_either_drug(self):
        tail = footer().replace("Patient Bolus Dose (mg) Morphine", "Patient Bolus Dose (mg) Hydromorphone")
        data = parsed(report((MORPHINE, HYDROMORPHONE), tail=tail))
        self.assertEqual(len(data["pca_settings"]), 1)
        self.assertEqual(data["pca_settings"][0]["dose"], "UNK")

    def test_footer_needs_one_corresponding_pca_medication_order(self):
        for names in ((), ("morphine injection 2 mg",), (HYDROMORPHONE,),
                      (MORPHINE, MORPHINE), (MORPHINE, MORPHINE.replace("30 mg/30 mL", "60 mg/30 mL"))):
            with self.subTest(names=names):
                self.assertNotIn("pca_settings", parsed(report(names)))

    def test_inactive_and_scheduled_titles_do_not_bind_settings(self):
        for name in ("[Held by provider] " + MORPHINE, "[Discontinued] " + MORPHINE,
                     MORPHINE + " (on hold)", "[START ON 2030-01-01] " + MORPHINE):
            with self.subTest(name=name):
                self.assertNotIn("pca_settings", parsed(report((name,))))
        for status in ("Held", "Discontinued", "Pending", ""):
            with self.subTest(status=status):
                data = parsed(report(fields="  Frequency: Continuous\n  Status: " + status + "\n"))
                self.assertNotIn("pca_settings", data)

    def test_explicit_active_status_is_accepted_but_missing_frequency_is_not(self):
        data = parsed(report(fields="  Frequency: Continuous\n  Status: Active\n"))
        self.assertIn("pca_settings", data)
        self.assertNotIn("pca_settings", parsed(report(fields="  Route: Intravenous\n")))

    def test_inactive_other_pca_does_not_replace_unique_active_order(self):
        data = parsed(report((MORPHINE, "[Held by provider] " + MORPHINE)))
        self.assertEqual(data["pca_settings"][0]["order_name"], MORPHINE)

    def test_footer_does_not_change_other_order_flags_or_diagnostics(self):
        extra = ("Imaging\n XR Chest 1 View\n  Frequency: Daily\n  Number of Occurrences: Until discontinued\n"
                 "PT\n PT evaluate and treat\n  Frequency: Once\n  Number of Occurrences: 1\n"
                 "Nursing\n Cornell Assessment of Pediatric Delirium\n  Frequency: Daily\n  Number of Occurrences: 7 Days\n")
        before = parsed(report(extra=extra, tail=""))
        after = parsed(report(extra=extra))
        after.pop("pca_settings")
        self.assertEqual(after, before)

    def test_pca_text_inside_order_comments_is_not_a_settings_block(self):
        data = parsed(report(fields="  Frequency: Continuous\n  Order Comments: Synthetic comment\n"))
        self.assertNotIn("pca_settings", data)

    def test_nonterminal_pca_text_does_not_swallow_following_orders(self):
        tail = footer() + "PT\n PT evaluate and treat\n  Frequency: Once\n  Number of Occurrences: 1\n"
        data = parsed(report(tail=tail))
        self.assertEqual(data["therapy_orders"], ["PT"])
        self.assertNotIn("pca_settings", data)


class PcaSchemaTests(unittest.TestCase):
    def test_legacy_snapshot_and_optional_empty_list_remain_valid(self):
        data = {"schema": 1, "rows": [], "capd_ordered": False}
        validate_active_orders(data)
        data["pca_settings"] = []
        validate_active_orders(data)

    def test_invalid_shape_and_units_are_rejected(self):
        valid = parsed(report())["pca_settings"]
        cases = [None, {}, [valid[0], valid[0]], valid * 3]
        for key, value in (("drug", "fentanyl"), ("drug", []), ("dose", "1.2 mcg"),
                           ("lockout_interval", "10 Minutes"), ("basal_rate", 0),
                           ("order_name", HYDROMORPHONE), ("order_name", "[Held by provider] " + MORPHINE)):
            row = deepcopy(valid[0])
            row[key] = value
            cases.append([row])
        extra = deepcopy(valid[0])
        extra["source"] = "unretained text"
        cases.append([extra])
        missing = deepcopy(valid[0])
        missing.pop("dose")
        cases.append([missing])
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    validate_pca_settings(case)


class PcaDisplayTests(unittest.TestCase):
    def test_three_labels_and_saved_values(self):
        sheet = sheet_for()
        self.assertEqual(pca_display_lines(sheet["medications"][0], sheet), [
            "Dose: 1.2 mg", "Lockout Interval: 10 min", "Basal Rate: 0.8 mg/hr"])

    def test_display_copy_metadata_is_ignored_and_sources_are_not_mutated(self):
        sheet = sheet_for()
        before = deepcopy(sheet)
        row = deepcopy(sheet["medications"][0])
        row.update({"_display_name": "short name", "_dose_per_kg": "do not use", "_pca_lines": ["not source"]})
        self.assertEqual(pca_display_lines(row, sheet), pca_display_lines(sheet["medications"][0], sheet))
        self.assertEqual(sheet, before)

    def test_missing_invalid_or_warned_sources_are_unknown(self):
        for change in ({"active_orders": None}, {"active_orders": {}},
                       {"import_warnings": {"ah": []}}, {"import_warnings": {"b": []}},
                       {"import_warnings": None}, {"medications": None}):
            with self.subTest(change=change):
                sheet = sheet_for()
                row = sheet["medications"][0]
                sheet.update(change)
                self.assertEqual(pca_display_lines(row, sheet), UNKNOWN_LINES)
        self.assertEqual(pca_display_lines(medication()), UNKNOWN_LINES)
        sheet = sheet_for()
        sheet.pop("active_orders")
        self.assertEqual(pca_display_lines(sheet["medications"][0], sheet), UNKNOWN_LINES)

    def test_no_concentration_dose_or_administration_rate_fallback(self):
        row = medication(dose="4 mg", last_rate="8 mL/hr", last_admin_rate="9 mg/hr")
        sheet = sheet_for([row], data=parsed(report(tail="")))
        self.assertEqual(pca_display_lines(row, sheet), UNKNOWN_LINES)

    def test_full_formulation_must_match_ah(self):
        row = medication(MORPHINE.replace("30 mg/30 mL", "60 mg/30 mL"))
        sheet = sheet_for([row])
        self.assertEqual(pca_display_lines(row, sheet), UNKNOWN_LINES)

    def test_name_case_space_and_known_connector_differences_match(self):
        row = medication("And: " + MORPHINE.upper().replace(" PCA ", "  PCA  "))
        sheet = sheet_for([row])
        self.assertEqual(pca_display_lines(row, sheet)[0], "Dose: 1.2 mg")

    def test_other_row_identifier_does_not_borrow_settings(self):
        sheet = sheet_for()
        self.assertEqual(pca_display_lines(medication(identifier="2"), sheet), UNKNOWN_LINES)

    def test_duplicate_included_pca_rows_do_not_share_one_settings_record(self):
        for name in (MORPHINE, MORPHINE.replace("30 mg/30 mL", "60 mg/30 mL")):
            with self.subTest(name=name):
                sheet = sheet_for([medication(), medication(name, identifier="2")])
                for row in sheet["medications"]:
                    self.assertEqual(pca_display_lines(row, sheet), UNKNOWN_LINES)

    def test_hidden_excluded_ignored_or_inactive_other_row_does_not_create_ambiguity(self):
        for change in ({"include": False}, {"hidden": True}, {"section": "Ignore"},
                       {"name": "[Held by provider] " + MORPHINE}):
            with self.subTest(change=change):
                other = medication(identifier="2", **change)
                sheet = sheet_for([medication(), other])
                self.assertEqual(pca_display_lines(sheet["medications"][0], sheet)[0], "Dose: 1.2 mg")
                self.assertEqual(pca_display_lines(other, sheet), UNKNOWN_LINES)

    def test_two_drugs_bind_their_own_values(self):
        data = parsed(report((MORPHINE, HYDROMORPHONE), tail=footer() + footer(
            "hydromorphone", dose="0.2 mg", lockout="12 Minutes", basal="0 mg/hr")))
        sheet = sheet_for([medication(), medication(HYDROMORPHONE, identifier="2")], data=data)
        self.assertEqual(pca_display_lines(sheet["medications"][0], sheet)[0], "Dose: 1.2 mg")
        self.assertEqual(pca_display_lines(sheet["medications"][1], sheet), [
            "Dose: 0.2 mg", "Lockout Interval: 12 min", "Basal Rate: 0 mg/hr"])


if __name__ == "__main__":
    unittest.main()
