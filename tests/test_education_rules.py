"""Synthetic matching without patient persistence or cross-patient inference."""
from copy import deepcopy
from datetime import datetime
import unittest

from education_rules import DEFAULT_CTS_SERVICES, matching_topic_ids
from importing import import_replacement
from lab_windows import EASTERN
from medications import parse_medications
from models import new_sheet, new_vault


NOW = datetime(2026, 12, 11, 9, tzinfo=EASTERN)


def rule(kind, value, match="contains"):
    return {"kind": kind, "value": value, "match": match}


def topic(*rules, mode="any", key="synthetic_topic"):
    return {"id": key, "enabled": True, "rules": list(rules), "match_mode": mode}


def patient(room="R9001", *, diagnosis="", medication="", mode="", service=""):
    sheet = new_sheet(room)
    sheet["fields"]["Diagnoses"] = diagnosis
    if medication:
        parsed = parse_medications("Medications:\n•\t" + "\t".join(
            (medication, "2 mcg/kg/min", "Intravenous", "Continuous", "", "", "")))
        assert not parsed.error
        sheet["medications"] = parsed.rows
    if mode:
        sheet["ventilation"] = {"mode": mode, "values": {}}
    if service:
        sheet["hospital_service"] = service
    return sheet


def match(topics, sheets, **kwargs):
    return matching_topic_ids(topics, sheets, as_of=NOW, **kwargs)


class EducationRuleTests(unittest.TestCase):
    def test_all_rules_must_match_one_patient_and_any_rule_can_match_one(self):
        criteria = [rule("diagnosis", "asthma"), rule("medication", "dobutamine")]
        separate = [patient(diagnosis="Asthma"), patient("R9002", medication="DOBUTamine infusion")]
        self.assertEqual(match([topic(*criteria, mode="all")], separate), [])
        self.assertEqual(match([topic(*criteria)], separate), ["synthetic_topic"])
        separate[0]["medications"] = deepcopy(separate[1]["medications"])
        self.assertEqual(match([topic(*criteria, mode="all")], separate), ["synthetic_topic"])

    def test_only_exact_configured_cts_services_are_excluded(self):
        teaching = topic(rule("medication", "dobutamine"))
        for service in DEFAULT_CTS_SERVICES:
            with self.subTest(service=service):
                self.assertEqual(match([teaching], [patient(medication="Dobutamine", service="  " + service.upper() + "  ")]), [])
        for service in ("Pediatric Cardiology", "Adult Cardiothoracic Surgery", "PICU", ""):
            with self.subTest(service=service):
                sheet = patient(diagnosis="HLHS\nTetralogy of Fallot", medication="Dobutamine", service=service)
                self.assertEqual(match([teaching], [sheet]), ["synthetic_topic"])
        sheet = patient(medication="Dobutamine", service="Synthetic exact CTS service")
        self.assertEqual(match([teaching], [sheet], excluded_services=[sheet["hospital_service"]]), [])
        self.assertEqual(match([teaching], [sheet], excluded_rooms=[sheet["room"]]), [])

    def test_failed_service_is_not_treated_as_a_confirmed_cts_label(self):
        sheet = patient(medication="Dobutamine", service=DEFAULT_CTS_SERVICES[0])
        sheet["import_warnings"]["a"] = [{"action": "not_updated"}]
        self.assertEqual(match([topic(rule("medication", "dobutamine"))], [sheet]), ["synthetic_topic"])

    def test_excluded_patient_cannot_supply_one_part_of_an_all_rule(self):
        criteria = topic(rule("medication", "dobutamine"), rule("ventilator_mode", "PRVC", "exact"), mode="all")
        sheets = [patient(medication="Dobutamine", mode="PRVC", service=DEFAULT_CTS_SERVICES[0]),
                  patient("R9002", mode="PRVC")]
        self.assertEqual(match([criteria], sheets), [])

    def test_diagnoses_are_literal_current_and_conflict_aware(self):
        teaching = topic(rule("diagnosis", "asthma"))
        for diagnosis in ("Asthma", "Possible asthma"):
            self.assertEqual(match([teaching], [patient(diagnosis=diagnosis)]), ["synthetic_topic"])
        for diagnosis in ("No asthma", "Family history of asthma", "Asthma resolved", "History of asthma", "Asthma\nAsthma ruled out"):
            with self.subTest(diagnosis=diagnosis):
                self.assertEqual(match([teaching], [patient(diagnosis=diagnosis)]), [])
        self.assertEqual(match([topic(rule("diagnosis", "asthma", "exact"))], [patient(diagnosis="Severe asthma")]), [])
        self.assertEqual(match([topic(rule("diagnosis", "A+B (synthetic)", "exact"))], [patient(diagnosis="A+B (synthetic)")]), ["synthetic_topic"])
        self.assertEqual(match([topic(rule("diagnosis", "asthma.*"))], [patient(diagnosis="Asthma")]), [])
        sheet = patient(diagnosis="Asthma")
        sheet["import_warnings"]["a"] = [{"action": "not_updated"}]
        self.assertEqual(match([teaching], [sheet]), [])
        sheet = patient()
        sheet["fields"]["Other"] = "Asthma"
        sheet["fields"]["Tasks"] = "Asthma"
        self.assertEqual(match([teaching], [sheet]), [])
        self.assertEqual(match([teaching], [sheet], settings={"diagnoses_destination": "Other"}), ["synthetic_topic"])

    def test_medication_status_visibility_and_source_field_are_respected(self):
        teaching = topic(rule("medication", "dobutamine"))
        for change in ({"include": False}, {"hidden": True}, {"section": "Ignore"},
                       {"last_admin_status": "stopped", "last_admin_rate": "", "last_admin_time": ""}):
            with self.subTest(change=change):
                sheet = patient(medication="Dobutamine infusion")
                sheet["medications"][0].update(change)
                self.assertEqual(match([teaching], [sheet]), [])
        for prefix in ("[Held by provider] ", "[Discontinued] ", "[START ON 12/01/2099] "):
            self.assertEqual(match([teaching], [patient(medication=prefix + "Dobutamine infusion")]), [])
        sheet = patient(medication="Dobutamine infusion")
        sheet["import_warnings"]["b"] = [{"action": "not_updated"}]
        self.assertEqual(match([teaching], [sheet]), [])
        sheet = patient(medication="Synthetic medication")
        sheet["medications"][0]["custom_text"] = "Dobutamine discussion"
        self.assertEqual(match([teaching], [sheet]), [])
        self.assertEqual(match([topic(rule("medication", "Dobutamine", "exact"))], [patient(medication="Dobutamine infusion")]), [])

    def test_canonical_mode_uses_only_confirmed_current_support(self):
        teaching = topic(rule("ventilator_mode", "PRVC", "exact"))
        sheet = patient(mode="Volume Targeted Pressure Control - Intermittent Mandatory Ventilation")
        self.assertEqual(match([teaching], [sheet]), ["synthetic_topic"])
        sheet["ventilation"] = {"mode": "PC", "values": {}, "mode_history": {
            "reported_at": "12/11/2026 0800", "other_modes": [{"mode": "PRVC", "values": {}, "reported_at": "12/10/2026 0800"}],
            "latest_confirmed": True, "notes": []}}
        self.assertEqual(match([teaching], [sheet]), [])
        sheet["ventilation"]["mode"] = "PRVC"
        sheet["ventilation"]["mode_history"]["other_modes"] = []
        sheet["ventilation"]["mode_history"]["latest_confirmed"] = False
        self.assertEqual(match([teaching], [sheet]), [])
        sheet = patient(mode="PRVC")
        sheet["import_warnings"]["cd"] = [{"action": "not_updated"}]
        self.assertEqual(match([teaching], [sheet]), [])
        sheet = patient()
        sheet["noninvasive"] = [{"device": "BiPAP", "values": {"IPAP": "12", "EPAP": "6"},
                                  "flow_inferred": False, "pressure_inferred": False}]
        self.assertEqual(match([topic(rule("ventilator_mode", "Bilevel Non Invasive Ventilation", "exact"))], [sheet]), ["synthetic_topic"])

    def test_overdose_group_reuses_current_toxicology_evidence(self):
        teaching = topic(rule("diagnosis_group", "overdose", "exact"))
        for diagnosis in ("Acetaminophen overdose", "Possible toxic ingestion", "Serotonin syndrome"):
            self.assertEqual(match([teaching], [patient(diagnosis=diagnosis)]), ["synthetic_topic"])
        for diagnosis in ("History of overdose", "Family history of overdose", "Overdose ruled out", "Food poisoning", "No overdose"):
            with self.subTest(diagnosis=diagnosis):
                self.assertEqual(match([teaching], [patient(diagnosis=diagnosis)]), [])
        self.assertEqual(match([teaching], [patient(medication="Naloxone")]), [])

    def test_actual_a_b_import_and_matching_do_not_change_source_or_topics(self):
        source = ("aaaaaaaa\nDiagnoses:\n1. Synthetic diagnosis\nHospital Service: Ped Cardiothoracic Surgery\naaaaaaaa\n"
                  "bbbbbbbb\nMedications:\n•\tDobutamine\t2 mcg/kg/min\tIntravenous\tContinuous\t\t\t\nbbbbbbbb\n")
        result = import_replacement("R9001", source, new_vault()["settings"])
        self.assertFalse(result.errors)
        topics = [topic(rule("medication", "Dobutamine"))]
        before = deepcopy((topics, result.sheet))
        self.assertEqual(match(topics, [result.sheet]), [])
        self.assertEqual((topics, result.sheet), before)
        other = patient("R9002", medication="Dobutamine")
        self.assertEqual(match(topics, [other]), ["synthetic_topic"])
        self.assertEqual(match(topics, [patient("R9003")]), [])
        self.assertEqual((topics, result.sheet), before)

    def test_topic_order_disabled_empty_and_invalid_rules(self):
        first = topic(rule("diagnosis", "asthma"), key="first")
        second = topic(rule("diagnosis", "asthma"), key="second")
        disabled = dict(first, id="disabled", enabled=False)
        self.assertEqual(match([first, disabled, topic(), second], [patient(diagnosis="Asthma")]), ["first", "second"])
        with self.assertRaises(ValueError):
            match([topic(rule("diagnosis_group", "anything", "exact"))], [patient()])
        with self.assertRaises(ValueError):
            match([topic(rule("ventilator_mode", "PRVC", "contains"))], [patient(mode="PRVC")])


if __name__ == "__main__":
    unittest.main()
