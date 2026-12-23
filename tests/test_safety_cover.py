"""Synthetic safety-cover selection, source handling, and day/score boundaries."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from uuid import uuid4

from lab_windows import EASTERN, display_clock
from devices import parse_devices
from noninvasive import parse_respiratory
from recurring_orders import parse_orders, recurring_frequency
from safety_cover import COVER_COLUMNS, COVER_LEGEND, safety_cover_rows


NOW = datetime(2026, 12, 7, 11, 0, tzinfo=EASTERN)


def device(kind="CVC", label="CVC Right IJ", date="11/28/2026", **changes):
    return {"id": uuid4().hex, "kind": kind, "label": label, "date": date, "size": "", "secured": "",
            "status": "", "include": True, "removed": False, **changes}


def handoff(room="P4102", u=None, v=None, capd=None, order=None, warnings=None):
    neuro = {"k": [], "l": [], "m": []}
    if capd is not None:
        neuro["y"] = [{"label": "CAPD", "value": str(capd), "section": "Neurologic", "include": True}]
    return {"room": room, "devices": {"rows": u} if u is not None else None,
            "neuro_devices": {"rows": v} if v is not None else None,
            "ventilation": None, "noninvasive": [],
            "neuro_vitals": neuro, "import_warnings": warnings or {},
            "active_orders": None if order is None else {"schema": 1, "rows": [], "capd_ordered": order}}


def cxr_order(frequency="Daily", name="XR Chest 1 View", duration="Until discontinued", category="imaging"):
    return {"category": category, "name": name, "frequency": frequency, "duration": duration}


def recurring_cxr(frequency="Daily", *, include=True, occurrences=10):
    parsed = parse_orders("Orders:\n- XR Chest 1 View\nTiming: Recurring (" + frequency + ")\nNumber of Occurrences: " + str(occurrences))
    if parsed.error or not parsed.data["rows"]:
        raise AssertionError("Synthetic recurring CXR fixture was not retained")
    parsed.data["rows"][0]["include"] = include
    return parsed.data


class SafetyCoverTests(unittest.TestCase):
    def test_columns_and_room_order(self):
        self.assertEqual([key for key, label in COVER_COLUMNS],
                         ["room", "age", "dosing_weight", "respiratory_support", "peep", "fio2", "airway_size", "central_line", "foley_days", "capd", "mrsa_screen", "rvp", "pt_ot", "ppi", "labs", "daily_cxr"])
        self.assertEqual([label for key, label in COVER_COLUMNS],
                         ["Room", "Age", "Med Dosing Weight", "Resp support", "PEEP", "FiO2", "Airway", "CVL / Day", "Foley Day", "CAPD Order/Score", "MRSA", "RVP", "PT/OT", "PPI", "Labs", "Daily CXR"])
        self.assertLessEqual(len(COVER_LEGEND), 2)
        rows = safety_cover_rows([handoff("P4209"), handoff("P4102")], NOW)
        self.assertEqual([row["room"] for row in rows], ["P4209", "P4102"])
        self.assertNotIn("patient", rows[0])

    def test_complete_row_and_input_immutability(self):
        source = handoff(u=[device("PICC", "PICC Left arm"),
                            device("Urinary catheter", "Foley", "12/05/2026")], capd=12, order=True)
        source["anthropometrics"] = {"age": "2 years 4 months"}
        source["fields"] = {"Diagnoses": "Synthetic primary condition\nSynthetic secondary condition"}
        before = deepcopy(source)
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual([row[key] for key, label in COVER_COLUMNS], ["P4102", "2y 4mo", "-", "-", "-", "-", "Not recorded", "PICC 10 !", "3", "Yes/12 !", "-", "-", "No", "No", "No", "No"])
        self.assertTrue(row["central_alert"] and row["capd_alert"])
        self.assertEqual(row["central_lines"][0]["insertion_date"], "2026-11-28")
        self.assertEqual(row["foleys"][0]["insertion_date"], "2026-12-05")
        self.assertEqual(source, before)

    def test_daily_cxr_accepts_explicit_daily_frequencies(self):
        for frequency in ("Daily", "QD", "Q.D.", "Daily imaging", "Q24H", "Every 24 hours", "Q1D",
                          "QAM", "Every morning", "Once daily", "Once a day", "Daily AM", "Every evening"):
            with self.subTest(frequency=frequency):
                source = handoff(order=False)
                source["active_orders"]["rows"] = [cxr_order(frequency)]
                row = safety_cover_rows([source], NOW)[0]
                self.assertEqual(row["daily_cxr"], "Yes")
                self.assertIs(row["daily_cxr_value"], True)

    def test_daily_cxr_rejects_explicit_non_daily_and_as_needed_schedules(self):
        for frequency in ("Once", "STAT", "PRN", "Daily PRN", "QD PRN", "Daily as needed", "On call",
                          "QOD", "Every other day", "BID", "Twice daily", "Weekly", "Q12H", "Q48H"):
            with self.subTest(frequency=frequency):
                source = handoff(order=False)
                source["active_orders"]["rows"] = [cxr_order(frequency)]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")

    def test_daily_cxr_ambiguous_frequency_is_unknown_and_positive_wins(self):
        for frequency in ("Per protocol", "See comments", "Routine", "Daily or every other day"):
            with self.subTest(frequency=frequency):
                source = handoff(order=False)
                source["active_orders"]["rows"] = [cxr_order("Once"), cxr_order(frequency)]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
                source["active_orders"]["rows"].append(cxr_order("QD"))
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")

    def test_daily_cxr_requires_chest_radiograph_order_title_and_imaging_category(self):
        source = handoff(order=False)
        for name in ("CT Chest", "US Chest", "Chest Ultrasound", "MRI Chest", "XR Shoulder with chest comparison",
                     "Review chest X-ray results", "XR Abdomen", "CBC"):
            with self.subTest(name=name):
                source["active_orders"]["rows"] = [cxr_order(name=name)]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")
        for name in ("XR Chest 1 View", "XR Chest Portable", "Chest X-ray", "CXR", "Radiograph of Chest"):
            with self.subTest(name=name):
                source["active_orders"]["rows"] = [cxr_order(name=name)]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")
        source["active_orders"]["rows"] = [cxr_order(category="lab")]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")

    def test_daily_cxr_inactive_title_does_not_establish_current_daily_order(self):
        for status in ("Held", "On hold", "Discontinued", "Cancelled", "Completed"):
            with self.subTest(status=status):
                source = handoff(order=False)
                source["active_orders"]["rows"] = [cxr_order(name="XR Chest 1 View (" + status + ")")]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")

    def test_daily_cxr_prefers_readable_active_orders_over_legacy_recurring_orders(self):
        source = handoff(order=False)
        source["recurring_orders"] = recurring_cxr()
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")
        source["active_orders"]["rows"] = [cxr_order("Weekly")]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")
        source["active_orders"]["rows"] = [cxr_order("QD")]
        source["import_warnings"]["r"] = [{"action": "orders_hidden"}]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")

    def test_failed_missing_or_invalid_active_orders_do_not_revive_old_recurring_orders(self):
        source = handoff(order=False, warnings={"ah": [{"action": "active_orders_hidden"}]})
        source["recurring_orders"] = recurring_cxr()
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        source.pop("active_orders")
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        source["active_orders"] = None
        source["import_warnings"] = {}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        source["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": "No"}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")

    def test_daily_cxr_legacy_recurring_orders_are_selected_positive_evidence_only(self):
        source = handoff()
        source.pop("active_orders")
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        for frequency in ("Daily", "QD", "QAM", "Daily imaging", "Every 24 hours"):
            with self.subTest(frequency=frequency):
                source["recurring_orders"] = recurring_cxr(frequency)
                self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")
        source["recurring_orders"] = recurring_cxr(include=False)
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        source["recurring_orders"] = recurring_cxr("Weekly")
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")
        source["recurring_orders"] = recurring_cxr()
        source["import_warnings"]["r"] = [{"action": "orders_hidden"}]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")

    def test_daily_cxr_does_not_derive_cadence_or_remaining_orders_from_count(self):
        source = handoff(order=False)
        source["active_orders"]["rows"] = [cxr_order("Once", duration="365 occurrences")]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "No")
        source["active_orders"]["rows"] = [cxr_order("Daily", duration="1 occurrence")]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")
        source.pop("active_orders")
        source["recurring_orders"] = recurring_cxr(occurrences=0)
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Yes")

    def test_daily_cxr_does_not_use_notes_or_ventilator_support(self):
        source = handoff()
        source["fields"] = {"Respiratory": "Daily CXR while intubated", "Diagnoses": "Respiratory failure"}
        source["devices"] = {"rows": [device("ETT", "ETT", size="4.5 mm")]}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["daily_cxr"], "Unknown")

    def test_recurring_qd_and_qam_aliases_remain_narrow(self):
        self.assertEqual(recurring_frequency("Recurring (QD)"), "Daily")
        self.assertEqual(recurring_frequency("Recurring (QAM)"), "Every morning")
        for timing in ("QD", "Recurring (QD PRN)", "Recurring (QAM once)", "Recurring (QD or PRN)"):
            self.assertIsNone(recurring_frequency(timing))

    def test_age_compacts_recorded_units_without_converting_amounts(self):
        for raw, expected in [("6 y.o.", "6y"), ("8 m.o.", "8mo"), ("10 days", "10d"),
                              ("2 years and 4 months", "2y 4mo"), ("3y2mo", "3y 2mo"),
                              ("5yand2m", "5y 2mo"), ("5yearsand2months", "5y 2mo"),
                              ("1.50 years", "1.50y"), ("18 months", "18mo"),
                              ("6 weeks 3 days", "6wk 3d"), ("0 days", "0d")]:
            with self.subTest(raw=raw):
                source = handoff()
                source["anthropometrics"] = {"age": raw}
                source["age_as_of"] = "2025-12-07"
                self.assertEqual(safety_cover_rows([source], NOW)[0]["age"], expected)

    def test_age_does_not_borrow_measurement_age_or_prose(self):
        source = handoff()
        source["anthropometrics"] = {"age": "", "bmi_age": "24 months", "hc_age": "12 weeks"}
        source["fields"] = {"Diagnoses": "Synthetic condition in a 2 year old",
                            "Demographics / Weight": "Age: 4 years"}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["age"], "-")
        source["anthropometrics"]["age"] = "Unknown"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["age"], "-")
        source["anthropometrics"]["age"] = "about two years"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["age"], "Unknown")

    def test_recorded_age_is_not_hidden_by_unrelated_source_warning(self):
        for section in ("a", "i", "n"):
            source = handoff(warnings={section: [{"action": "not_updated"}]})
            source["anthropometrics"] = {"age": "18 months"}
            self.assertEqual(safety_cover_rows([source], NOW)[0]["age"], "18mo")

    def test_primary_diagnosis_preserves_first_listed_wording_and_abbreviation(self):
        for raw, expected in [("Acute hypoxemic respiratory failure\nRSV bronchiolitis", "Acute hypoxemic respiratory failure"),
                              ("ARF / RSV\nSecondary synthetic condition", "ARF / RSV"),
                              ("Diagnoses:\n1. Acute respiratory failure\nwith hypoxemia\n2. Other condition", "Acute respiratory failure with hypoxemia"),
                              ("- First synthetic diagnosis\n- Second synthetic diagnosis", "First synthetic diagnosis")]:
            with self.subTest(raw=raw):
                source = handoff()
                source["fields"] = {"Diagnoses": raw}
                self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], expected)

    def test_explicit_primary_diagnosis_precedes_first_listed_fallback(self):
        for raw in ("Other condition\nPrimary diagnosis: RSV bronchiolitis",
                    "Other condition\nPrincipal problem: RSV bronchiolitis",
                    "Other condition\nRSV bronchiolitis (Primary)",
                    "Other condition\nPrimary diagnosis:\nRSV bronchiolitis",
                    "1. Other condition\nPrimary diagnosis: RSV bronchiolitis"):
            with self.subTest(raw=raw):
                source = handoff()
                source["fields"] = {"Diagnoses": raw}
                self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], "RSV bronchiolitis")

    def test_primary_disease_wording_is_not_a_designation(self):
        source = handoff()
        source["fields"] = {"Diagnoses": "First listed condition\nPrimary ciliary dyskinesia\nPrimary pulmonary hypertension"}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], "First listed condition")
        source["fields"]["Diagnoses"] = "Primary ciliary dyskinesia\nOther condition"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], "Primary ciliary dyskinesia")

    def test_missing_diagnosis_does_not_use_generated_or_other_system_content(self):
        source = handoff()
        source["fields"] = {"Diagnoses": "", "Respiratory": "Respiratory failure"}
        source["problem_review"] = {"text": "Synthetic problem"}
        source["anthropometrics"] = {"age": "4 years", "bmi": "17 kg/m²"}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], "-")
        self.assertEqual(safety_cover_rows([handoff()], NOW)[0]["age"], "-")
        self.assertEqual(safety_cover_rows([handoff()], NOW)[0]["primary_diagnosis"], "-")

    def test_failed_diagnosis_import_does_not_promote_retained_text(self):
        source = handoff(warnings={"a": [{"action": "not_updated"}]})
        source["fields"] = {"Diagnoses": "Previously recorded synthetic condition"}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["primary_diagnosis"], "Unknown")

    def test_multiple_central_types_and_days_align(self):
        source = handoff(u=[device("PICC", "PICC Left arm", "12/06/2026"),
                            device("CVC", "CVC Broviac Right chest", "11/27/2026"),
                            device("CVC", "CVL Femoral", "12/07/2026")])
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["central_access"], "PICC\nBroviac\nCVL")
        self.assertEqual(row["central_days"], "2\n11 !\n1")
        self.assertEqual([line["type"] for line in row["central_lines"]], ["PICC", "Broviac", "CVL"])

    def test_duplicate_u_v_lines_deduplicate_without_merging_distinct_lines(self):
        a = device(label="CVC Right IJ", date="11/28/26")
        duplicate = device("Other", "CVL right  IJ", "11/28/2026")
        b = device(label="CVC Left IJ", date="11/28/2026")
        row = safety_cover_rows([handoff(u=[a, b], v=[duplicate])], NOW)[0]
        self.assertEqual(len(row["central_lines"]), 2)
        self.assertEqual(row["central_days"], "10 !\n10 !")

    def test_repeated_named_broviac_keeps_one_line(self):
        a = device(label="CVC Broviac Right chest")
        b = device(label="Broviac right chest")
        row = safety_cover_rows([handoff(u=[a], v=[b])], NOW)[0]
        self.assertEqual(row["central_access"], "Broviac")
        self.assertEqual(row["central_days"], "10 !")

    def test_day_one_and_alert_boundary(self):
        for date, expected, alert in [("12/07/2026", "1", False),
                                      ("11/29/2026", "9", False), ("11/28/2026", "10 !", True)]:
            with self.subTest(date=date):
                row = safety_cover_rows([handoff(u=[device(date=date)])], NOW)[0]
                self.assertEqual(row["central_days"], expected)
                self.assertEqual(row["central_alert"], alert)

    def test_days_follow_eastern_midnight(self):
        source = handoff(u=[device(date="12/07/2026")])
        for instant, expected in [(datetime(2026, 12, 8, 4, 59, tzinfo=timezone.utc), "1"),
                                   (datetime(2026, 12, 8, 5, 0, tzinfo=timezone.utc), "2")]:
            with self.subTest(instant=instant):
                self.assertEqual(safety_cover_rows([source], instant)[0]["central_days"], expected)
        with display_clock(NOW):
            self.assertEqual(safety_cover_rows([source])[0]["central_days"], "1")

    def test_missing_invalid_and_future_dates_do_not_create_days(self):
        for date in ("", "02/30/2026", "not a date", "12/08/2026"):
            with self.subTest(date=date):
                row = safety_cover_rows([handoff(u=[device(date=date), device("Urinary catheter", "Foley", date)])], NOW)[0]
                self.assertEqual(row["central_days"], "Unknown")
                self.assertEqual(row["foley_days"], "Day unk")
                self.assertFalse(row["central_alert"])

    def test_foley_days_are_numeric_without_yes_no(self):
        row = safety_cover_rows([handoff(u=[device("Urinary catheter", "Foley", "12/07/2026")])], NOW)[0]
        self.assertEqual(row["foley_days"], "1")
        self.assertEqual(row["central_access"], "-")

    def test_duplicate_foley_aliases_do_not_repeat_days(self):
        source = handoff(u=[device("Urinary catheter", "Foley 8 Fr", "12/05/26")],
                         v=[device("Urinary catheter", "Urethral catheter 8 Fr", "12/05/2026")])
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["foley_days"], "3")
        self.assertEqual(len(row["foleys"]), 1)

    def test_distinct_foleys_keep_separate_days(self):
        source = handoff(u=[device("Urinary catheter", "Foley 8 Fr", "12/05/26"),
                            device("Urinary catheter", "Foley 6 Fr", "12/07/26")])
        self.assertEqual(safety_cover_rows([source], NOW)[0]["foley_days"], "3\n1")

    def test_nonfoley_urinary_devices_are_excluded(self):
        for label in ("Suprapubic catheter", "External urinary catheter", "Urinary catheter Intermittent",
                      "Urinary catheter (straight)", "Foley in/out"):
            with self.subTest(label=label):
                row = safety_cover_rows([handoff(u=[device("Urinary catheter", label)])], NOW)[0]
                self.assertEqual(row["foley_days"], "-")

    def test_piv_and_arterial_line_are_not_central_access(self):
        source = handoff(u=[device("PIV", "PIV arm"), device("Arterial line", "Arterial line radial")])
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["central_access"], "-")
        self.assertEqual(row["central_days"], "-")

    def test_hidden_and_removed_devices_do_not_show(self):
        a, b, c = device(), device(label="PICC Left arm", kind="PICC"), device("Urinary catheter", "Foley")
        a["include"] = False
        b["removed"] = True
        c["include"] = False
        row = safety_cover_rows([handoff(u=[a, b, c])], NOW)[0]
        self.assertEqual(row["central_access"], "-")
        self.assertEqual(row["foley_days"], "-")

    def test_failed_source_is_unknown_and_other_source_stays_visible(self):
        source = handoff(u=[device()], v=[device("PICC", "PICC Left arm", "12/07/2026")],
                         warnings={"u": [{"action": "devices_hidden"}]})
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["central_access"], "PICC\nUnknown")
        self.assertEqual(row["central_days"], "1\nUnknown")
        self.assertEqual(row["foley_days"], "Unknown")
        self.assertTrue(row["device_source_unavailable"])

    def test_omitted_device_row_does_not_establish_absence(self):
        source = handoff(u=[], warnings={"u": [{"action": "row_omitted", "code": "device_unrecognized"}]})
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["central_access"], "Unknown")
        self.assertEqual(row["foley_days"], "Unknown")

    def test_missing_optional_neuro_snapshot_does_not_hide_main_inventory(self):
        row = safety_cover_rows([handoff(u=[device()])], NOW)[0]
        self.assertEqual(row["central_access"], "CVL")
        self.assertEqual(row["foley_days"], "-")
        self.assertFalse(row["device_data_unknown"])

    def test_no_saved_devices_are_labeled_not_listed(self):
        row = safety_cover_rows([handoff()], NOW)[0]
        self.assertEqual(row["central_access"], "-")
        self.assertEqual(row["central_days"], "-")
        self.assertEqual(row["foley_days"], "-")
        self.assertTrue(row["device_data_unknown"])

    def test_capd_order_yes_no_unknown_independent_of_score(self):
        for flag, text in [(True, "Yes"), (False, "No"), (None, "Unknown")]:
            with self.subTest(flag=flag):
                row = safety_cover_rows([handoff(order=flag, capd=12)], NOW)[0]
                self.assertEqual(row["capd_order"], text)
                self.assertEqual(row["capd_order_value"], flag)
                self.assertEqual(row["capd_score"], "12 !")

    def test_failed_order_import_is_not_reported_as_no(self):
        source = handoff(order=False, warnings={"ah": [{"action": "active_orders_hidden"}]})
        self.assertEqual(safety_cover_rows([source], NOW)[0]["capd_order"], "Unknown")

    def test_invalid_order_snapshot_is_unknown(self):
        source = handoff(order=False)
        source["active_orders"]["capd_ordered"] = "No"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["capd_order"], "Unknown")

    def test_capd_zero_and_high_boundary(self):
        for score, text, alert in [(0, "0", False), (8, "8", False), (9, "9 !", True), (32, "32 !", True)]:
            with self.subTest(score=score):
                row = safety_cover_rows([handoff(capd=score)], NOW)[0]
                self.assertEqual(row["capd_score"], text)
                self.assertEqual(row["capd_alert"], alert)
                self.assertEqual(row["capd_value"], score)

    def test_capd_missing_invalid_excluded_or_failed_is_not_recorded(self):
        missing = handoff()
        invalid = handoff(capd=33)
        excluded = handoff(capd=12)
        excluded["neuro_vitals"]["y"][0]["include"] = False
        failed = handoff(capd=12, warnings={"y": [{"action": "not_updated"}]})
        for source in (missing, invalid, excluded, failed):
            with self.subTest(source=source):
                row = safety_cover_rows([source], NOW)[0]
                self.assertEqual(row["capd_score"], "Not recorded")
                self.assertFalse(row["capd_alert"])

    def test_new_low_score_replaces_prior_high_flag(self):
        source = handoff(capd=12)
        self.assertTrue(safety_cover_rows([source], NOW)[0]["capd_alert"])
        source["neuro_vitals"]["y"][0]["value"] = "3"
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["capd_score"], "3")
        self.assertFalse(row["capd_alert"])
        self.assertNotIn("capd_time", row)

    def test_empty_selection_stays_empty(self):
        self.assertEqual(safety_cover_rows([], NOW), [])

    def test_supported_current_vent_modes_have_simple_label(self):
        for mode, expected in (("PRVC", "PRVC"), ("PC", "PC"), ("PS-CPAP", "CPAP -"),
                               ("HFOV", "HFOV"), ("AVAPS", "AVAPS"), ("NAVA", "NAVA - P-")):
            with self.subTest(mode=mode):
                source = handoff()
                source["ventilation"] = {"mode": mode, "values": {}}
                self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], expected)

    def test_real_combined_hfnc_bipap_parser_snapshot(self):
        parsed = parse_respiratory("Vent Mode: Bilevel Non Invasive Ventilation",
                                   "O2 Delivery Method: High Flow Nasal Cannula\nO2 Flow Rate (L/min): 12\nIPAP: 12\nEPAP: 6\nFiO2: 35")
        self.assertFalse(parsed.error)
        source = handoff()
        source["ventilation"], source["noninvasive"] = parsed.invasive, parsed.devices
        before = deepcopy(source)
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "BIPAP 12/6\nHFNC 12L")
        self.assertEqual(source, before)

    def test_accepted_inferred_support_labels_are_retained(self):
        source = handoff()
        source["noninvasive"] = [
            {"device": "BiPAP", "values": {"IPAP": "12", "EPAP": "6"}, "flow_inferred": False, "pressure_inferred": True},
            {"device": "HFNC", "values": {"Flow": "12"}, "flow_inferred": True, "pressure_inferred": False},
        ]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "BIPAP 12/6\nHFNC 12L")

    def test_distinct_niv_names_are_preserved(self):
        for name, values, expected in [("HFNC", {"Flow": "12"}, "HFNC 12L"),
                                        ("BiPAP", {"IPAP": "12", "EPAP": "6"}, "BIPAP 12/6"),
                                        ("CPAP", {"EPAP": "6"}, "CPAP 6"),
                                        ("Nasal cannula", {"Flow": "1"}, "NC"),
                                        ("AVAPS NIV", {}, "AVAPS"), ("NAVA NIV", {}, "NAVA - P-")]:
            with self.subTest(name=name):
                source = handoff()
                source["noninvasive"] = [{"device": name, "values": values, "flow_inferred": False, "pressure_inferred": False}]
                self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], expected)

    def test_failed_resp_import_never_uses_retained_support(self):
        for key in ("cd", "c", "d"):
            with self.subTest(key=key):
                source = handoff(warnings={key: [{"action": "not_updated"}]})
                source["ventilation"] = {"mode": "PRVC", "values": {}}
                self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "?")

    def test_unknown_current_mode_does_not_borrow_old_mode(self):
        source = handoff()
        source["ventilation"] = {"mode": "Unrecognized current mode", "values": {}, "mode_history": {
            "reported_at": "2026-12-07T10:00", "latest_confirmed": True, "notes": [],
            "other_modes": [{"mode": "PRVC", "values": {}, "reported_at": "2026-12-07T09:00"}],
        }}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "?")

    def test_supported_manual_mode_still_establishes_selected_mode(self):
        source = handoff()
        source["ventilation"] = {"mode": "PRVC", "values": {}, "mode_history": {
            "reported_at": "", "latest_confirmed": False,
            "notes": ["The first mode was edited after import. Verify the displayed order against the current settings."],
            "other_modes": [{"mode": "PC", "values": {}, "reported_at": "2026-12-07T09:00"}],
        }}
        source["sbs_vent_mode"] = "PRVC"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "PRVC")

    def test_prior_mode_entries_do_not_add_current_support(self):
        source = handoff()
        source["ventilation"] = {"mode": "PRVC", "values": {}, "mode_history": {
            "reported_at": "2026-12-07T10:00", "latest_confirmed": True, "notes": [],
            "other_modes": [{"mode": "PS-CPAP", "values": {}, "reported_at": "2026-12-07T09:00", "include": True}],
        }}
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "PRVC")

    def test_two_saved_current_supports_both_print_without_filling_missing_settings(self):
        source = handoff()
        source["ventilation"] = {"mode": "PRVC", "values": {}}
        source["noninvasive"] = [{"device": "HFNC", "values": {}, "flow_inferred": False, "pressure_inferred": False}]
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "PRVC\nHFNC -")

    def test_explicit_blank_current_source_does_not_restore_retained_vent(self):
        source = handoff()
        source["ventilation"] = {"mode": "PRVC", "values": {}}
        source["sbs_vent_mode"] = ""
        self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "?")

    def test_airway_itself_does_not_establish_vent_support(self):
        for kind in ("ETT", "Trach"):
            source = handoff(u=[device(kind, kind, size="4.0 mm")])
            self.assertEqual(safety_cover_rows([source], NOW)[0]["respiratory_support"], "-")

    def test_current_ett_size_beats_removed_history(self):
        source = handoff(u=[device("ETT", "ETT", size="4.5 mm"),
                            device("ETT", "ETT", size="3.5 mm", removed=True)])
        before = deepcopy(source)
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["airway_size"], "ETT 4.5 mm")
        self.assertFalse(row["airway_history"])
        self.assertEqual(source, before)

    def test_current_missing_size_not_filled_from_history_or_depth(self):
        source = handoff(u=[device("ETT", "ETT 4.0 mm", size="", secured="15 cm"),
                            device("ETT", "ETT", size="3.5 mm", removed=True)])
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["airway_size"], "ETT Unknown")
        self.assertFalse(row["airway_history"])

    def test_removed_only_ett_size_is_available_as_history(self):
        source = handoff(u=[device("ETT", "ETT", size="4.0 mm", removed=True)])
        source["noninvasive"] = [{"device": "HFNC", "values": {}, "flow_inferred": False, "pressure_inferred": False}]
        row = safety_cover_rows([source], NOW)[0]
        self.assertEqual(row["airway_size"], "ETT 4.0 mm")
        self.assertEqual(row["respiratory_support"], "HFNC -")
        self.assertTrue(row["airway_history"])

    def test_conflicting_sizes_not_selected_by_date_or_row_order(self):
        for removed in (False, True):
            with self.subTest(removed=removed):
                rows = [device("ETT", "ETT", "12/01/2026", size="3.5 mm", removed=removed),
                        device("ETT", "ETT", "12/07/2026", size="4.5 mm", removed=removed)]
                for entries in (rows, list(reversed(rows))):
                    self.assertEqual(safety_cover_rows([handoff(u=entries)], NOW)[0]["airway_size"], "ETT Unknown")

    def test_duplicate_same_airway_size_does_not_repeat(self):
        source = handoff(u=[device("ETT", "ETT", size="4.5 mm")], v=[device("ETT", "ETT", size="4.5 mm")])
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT 4.5 mm")

    def test_equivalent_numeric_airway_sizes_deduplicate_without_unit_inference(self):
        source = handoff(u=[device("ETT", "ETT", size="4 mm")], v=[device("ETT", "ETT", size="4.0mm")])
        before = deepcopy(source)
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT 4 mm")
        self.assertEqual(source, before)
        source["neuro_devices"]["rows"][0]["size"] = "4.5 mm"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT Unknown")
        source["neuro_devices"]["rows"][0]["size"] = "4"
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT Unknown")

    def test_active_airway_not_removed_by_assessment_prose(self):
        for text in ("not extubated", "history of difficult airway", "possible wean", "removed dressing"):
            with self.subTest(text=text):
                source = handoff(u=[device("ETT", "ETT", size="4.5 mm", status=text)])
                row = safety_cover_rows([source], NOW)[0]
                self.assertEqual(row["airway_size"], "ETT 4.5 mm")
                self.assertFalse(row["airway_history"])

    def test_failed_airway_source_blocks_retained_size(self):
        source = handoff(u=[device("ETT", "ETT", size="4.5 mm")], warnings={"u": [{"action": "devices_hidden"}]})
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "Unknown")

    def test_known_current_airway_from_other_source_survives_partial_failure(self):
        source = handoff(u=[device("ETT", "ETT", size="4.5 mm")],
                         v=[device("ETT", "ETT", size="3.5 mm")], warnings={"u": [{"action": "devices_hidden"}]})
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT 3.5 mm")

    def test_failed_source_does_not_promote_history_to_current_last_size(self):
        source = handoff(v=[device("ETT", "ETT", size="3.5 mm", removed=True)], warnings={"u": [{"action": "devices_hidden"}]})
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "Unknown")

    def test_excluded_airway_size_is_not_printed(self):
        row = safety_cover_rows([handoff(u=[device("ETT", "ETT", size="4.5 mm", include=False)])], NOW)[0]
        self.assertEqual(row["airway_size"], "Not recorded")

    def test_existing_trach_labels_keep_nominal_size_without_invented_mm(self):
        for label, expected in [("Surgical Airway Bivona Cuffed 4.0", "Trach 4.0"),
                                ("Surgical Airway Shiley Cuffed 6", "Trach 6"),
                                ("Trach 3.5 mm", "Trach 3.5 mm"),
                                ("Trach Size: 4.0", "Trach 4.0"),
                                ("Trach ID 4.0 mm OD 6.0 mm Length 41 mm", "Trach 4.0 mm")]:
            with self.subTest(label=label):
                source = handoff(u=[device("Trach", label)])
                self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], expected)
        parsed = parse_devices("Surgical Airway Bivona Cuffed 4.0-Status: Secured")
        self.assertFalse(parsed.error)
        self.assertEqual(safety_cover_rows([handoff(u=parsed.data["rows"])], NOW)[0]["airway_size"], "Trach 4.0")

    def test_trach_depth_length_gauge_ranges_and_wrong_units_are_not_size(self):
        for label in ("Trach Bivona length 41 mm", "Trach 12 Fr", "Trach size 4 cm", "Trach size 4 centimeters",
                      "Trach size 4-5", "Trach size 4 to 5", "Trach size 4 / 5", "Trach size 4 or 5",
                      "Trach size 4, 5", "Trach size 4 mm and 5 mm", "Trach size 4 mm ID 3.5 mm"):
            with self.subTest(label=label):
                source = handoff(u=[device("Trach", label, secured="15 cm")])
                self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "Trach Unknown")

    def test_current_ett_and_trach_sizes_remain_identified(self):
        source = handoff(u=[device("ETT", "ETT", size="4.5 mm"), device("Trach", "Trach Bivona Cuffed 3.5")])
        self.assertEqual(safety_cover_rows([source], NOW)[0]["airway_size"], "ETT 4.5 mm / Trach 3.5")


if __name__ == "__main__":
    unittest.main()
