"""Structured ICP/CPP education triggers with synthetic handoffs only."""
from copy import deepcopy
from datetime import datetime
import unittest

from devices import parse_devices
from education_rules import has_icp_cpp_monitoring, matching_topic_ids
from importing import import_replacement
from lab_windows import EASTERN
from models import new_sheet, new_vault, validate_sheet
from note_neuro import select_neuro_variant
from observations import parse_neuro


NOW = datetime(2026, 12, 11, 9, tzinfo=EASTERN)
MONITOR = {"kind": "monitoring", "value": "icp_cpp", "match": "exact"}


def topic(*rules, mode="any", enabled=True):
    return {"id": "synthetic_monitoring", "enabled": enabled,
            "rules": list(rules or (MONITOR,)), "match_mode": mode}


def patient(room="R9001", reading="", diagnosis=""):
    sheet = new_sheet(room)
    sheet["fields"]["Diagnoses"] = diagnosis
    if reading:
        result = parse_neuro(reading, "m")
        assert not result.error, result.error
        sheet["neuro_vitals"]["m"] = result.rows
    return sheet


def with_device(sheet, text="ICP monitor 12/11/2026-Status: In place", source="v"):
    result = parse_devices(text, source)
    assert not result.error, result.error
    sheet["devices" if source == "u" else "neuro_devices"] = result.data
    return sheet


def matched(sheet, teaching=None, **kwargs):
    return matching_topic_ids([teaching or topic()], [sheet], as_of=NOW, **kwargs)


class EducationMonitoringTests(unittest.TestCase):
    def test_current_numeric_icp_cpp_and_ranges_include_true_zero(self):
        for reading in ("ICP Mean (mmHg): 5 mmHg", "CPP: 65 mmHg", "Last ICP: 0",
                        "Last CPP: 0", "ICP Range: 1-22", "CPP Range: 50-75",
                        "ICP Range: 1-22\nLast ICP: 10", "Last CPP: (!) 65 mmHg"):
            with self.subTest(reading=reading):
                sheet = patient(reading=reading)
                validate_sheet(sheet)
                self.assertTrue(has_icp_cpp_monitoring(sheet, as_of=NOW))
                self.assertEqual(matched(sheet), ["synthetic_monitoring"])

    def test_excluded_unknown_and_failed_observation_sources_do_not_match(self):
        for change in ("excluded", "failed", "unknown", "not monitored", "future text", "invalid"):
            with self.subTest(change=change):
                sheet = patient(reading="Last CPP: 65")
                row = sheet["neuro_vitals"]["m"][0]
                if change == "excluded":
                    row["include"] = False
                elif change == "failed":
                    sheet["import_warnings"]["m"] = [{"action": "not_updated"}]
                elif change == "invalid":
                    row["include"] = "yes"
                else:
                    row["value"] = {"unknown": "UNK", "not monitored": "not monitored",
                                    "future text": "will monitor 65"}[change]
                self.assertEqual(matched(sheet), [])
        self.assertEqual(matched(patient()), [])
        self.assertEqual(matched(patient(reading="ICP Trends\nNo data recorded")), [])

    def test_diagnoses_and_free_text_alone_never_establish_monitoring(self):
        for text in ("Traumatic brain injury", "ICP monitoring", "EVD in place",
                     "CPP monitoring", "ICP 10 and CPP 65"):
            with self.subTest(text=text):
                sheet = patient(diagnosis=text)
                sheet["fields"]["Neurologic"] = text
                self.assertEqual(matched(sheet), [])

    def test_explicit_stopped_monitoring_overrides_retained_measurements(self):
        for text in ("ICP monitoring discontinued", "CPP monitoring stopped",
                     "Cerebral perfusion pressure monitoring discontinued", "EVD removed"):
            with self.subTest(text=text):
                sheet = patient(reading="Last ICP: 10\nLast CPP: 65")
                sheet["fields"]["Neurologic"] = text
                self.assertEqual(matched(sheet), [])

    def test_current_included_devices_from_both_inventories_match(self):
        for source in ("u", "v"):
            for text in ("ICP monitor 12/11/2026-Status: In place",
                         "Intracranial Pressure/Ventriculostomy Ventricular drainage catheter with ICP microsensor-Drain Status: Clamped",
                         "EVD 12/10/2026-Drain Status: UNK"):
                with self.subTest(source=source, text=text):
                    sheet = with_device(patient(), text, source)
                    validate_sheet(sheet)
                    self.assertEqual(matched(sheet), ["synthetic_monitoring"])

    def test_removed_planned_hidden_future_or_unrelated_devices_do_not_match(self):
        for text in ("[Removed] ICP monitor 12/11/2026-Status: Removed",
                     "ICP monitor 12/11/2026-Status: Discontinued",
                     "ICP monitor 12/11/2026-Status: Stopped",
                     "ICP monitor 12/11/2026-Status: Planned",
                     "ICP monitor 12/11/2026-Status: To be placed tomorrow",
                     "ICP monitor 12/11/2026-Status: Not currently in place",
                     "ICP monitor 12/12/2026-Status: In place",
                     "Intracranial Pressure/Ventriculostomy Lumbar Drain-Drain Status: Clamped"):
            with self.subTest(text=text):
                self.assertEqual(matched(with_device(patient(), text)), [])
        sheet = with_device(patient())
        sheet["neuro_devices"]["rows"][0]["include"] = False
        self.assertEqual(matched(sheet), [])
        sheet = with_device(patient())
        sheet["fields"]["Neurologic"] = "ICP monitoring discontinued"
        self.assertEqual(matched(sheet), [])

    def test_import_failures_hide_only_the_failed_source(self):
        for source, field, action in (("u", "devices", "devices_hidden"),
                                      ("v", "neuro_devices", "neuro_devices_hidden")):
            with self.subTest(source=source):
                sheet = with_device(patient(), source=source)
                sheet["import_warnings"][source] = [{"action": action}]
                self.assertEqual(matched(sheet), [])
                sheet["neuro_vitals"]["m"] = parse_neuro("Last CPP: 65", "m").rows
                self.assertEqual(matched(sheet), ["synthetic_monitoring"])
                self.assertIsNotNone(sheet[field])
        sheet = with_device(patient(reading="Last ICP: 10"))
        sheet["import_warnings"]["m"] = [{"action": "not_updated"}]
        self.assertEqual(matched(sheet), ["synthetic_monitoring"])

    def test_tbi_note_priority_does_not_hide_a_monitored_patient(self):
        sheet = patient(reading="Last ICP: 10", diagnosis="Traumatic brain injury")
        self.assertEqual(select_neuro_variant(sheet)["variant"], "tbi")
        self.assertEqual(matched(sheet), ["synthetic_monitoring"])

    def test_any_all_rules_stay_within_one_patient(self):
        diagnosis = {"kind": "diagnosis", "value": "asthma", "match": "contains"}
        sheets = [patient(reading="Last CPP: 65"), patient("R9002", diagnosis="Asthma")]
        self.assertEqual(matching_topic_ids([topic(MONITOR, diagnosis, mode="all")], sheets, as_of=NOW), [])
        self.assertEqual(matching_topic_ids([topic(MONITOR, diagnosis)], sheets, as_of=NOW), ["synthetic_monitoring"])
        sheets[0]["fields"]["Diagnoses"] = "Asthma"
        self.assertEqual(matching_topic_ids([topic(MONITOR, diagnosis, mode="all")], sheets, as_of=NOW), ["synthetic_monitoring"])

    def test_cts_exclusion_and_disabled_topics_still_apply(self):
        sheet = patient(reading="Last ICP: 10")
        sheet["hospital_service"] = "Pediatric Cardiothoracic Surgery"
        self.assertEqual(matched(sheet), [])
        sheet["hospital_service"] = "Pediatric Cardiology"
        self.assertEqual(matched(sheet), ["synthetic_monitoring"])
        self.assertEqual(matched(sheet, topic(enabled=False)), [])

    def test_monitoring_rule_validation_is_exact_and_bounded(self):
        for rule in ({"kind": "monitoring", "value": "anything", "match": "exact"},
                     {"kind": "monitoring", "value": "icp_cpp", "match": "contains"}):
            with self.subTest(rule=rule):
                with self.assertRaises(ValueError):
                    matched(patient(reading="Last ICP: 10"), topic(rule))

    def test_actual_m_and_v_imports_are_read_without_mutation(self):
        for section, content in (("m", "ICP Range: 0-22\nLast ICP: 10\nLast CPP: 65"),
                                 ("v", "ICP monitor 12/11/2026-Status: In place")):
            with self.subTest(section=section):
                delimiter = section * 8
                raw = ("aaaaaaaa\nDiagnoses:\n1. Traumatic brain injury\nHospital Service: PICU\naaaaaaaa\n" +
                       delimiter + "\n" + content + "\n" + delimiter + "\n")
                imported = import_replacement("R9001", raw, new_vault()["settings"])
                self.assertEqual(imported.errors, [])
                self.assertIsNotNone(imported.sheet)
                teaching = topic()
                before = deepcopy((teaching, imported.sheet))
                self.assertEqual(matched(imported.sheet, teaching), ["synthetic_monitoring"])
                self.assertEqual((teaching, imported.sheet), before)
        raw = ("aaaaaaaa\nDiagnoses:\n1. Asthma\nHospital Service: Pediatric Cardiothoracic Surgery\naaaaaaaa\n"
               "mmmmmmmm\nLast CPP: 65\nmmmmmmmm\n")
        imported = import_replacement("R9001", raw, new_vault()["settings"])
        self.assertEqual(imported.errors, [])
        self.assertEqual(matched(imported.sheet), [])


if __name__ == "__main__":
    unittest.main()
