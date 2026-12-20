"""Regression checks for the pending PICU diagnosis and medication requests."""
from copy import deepcopy

import pytest

from categories import default_categories, target_snapshot
from diagnostic_triggers import toxidrome_evidence
from electrolyte_evidence import electrolyte_diagnosis_ids, electrolyte_supported_ids, filtered_electrolyte_diagnoses
from lab_windows import clock
from labs import parse_labs
from medications import parse_medications
from models import new_sheet
from note_generator import generate_note, get_phrase_catalog


def make_sheet(diagnoses="", orders=(), labs=()):
    sheet = new_sheet("P4102")
    sheet["fields"]["Diagnoses"] = diagnoses
    for name, route, frequency in orders:
        parsed = parse_medications("Medications:\n• " + "\t".join((name, "1 mg", route or "UNK", frequency, "", "", "")))
        assert not parsed.error
        sheet["medications"].extend(parsed.rows)
    if labs:
        stamp = clock().strftime("%m/%d/%Y %H:%M")
        result = parse_labs("Labs:\n" + "\n".join("\t".join((name, value, stamp)) for name, value in labs))
        assert not result.error
        sheet["labs"] = result.data
    return sheet


def tokens(sheet, **kwargs):
    return generate_note(sheet, **kwargs)["selected_plan_tokens"]


@pytest.mark.parametrize("diagnosis", [
    "Drug overdose", "Suspected toxic ingestion", "Acetaminophen poisoning",
    "Anticholinergic toxidrome", "Serotonin syndrome", "Ethanol intoxication",
    "T39.1X1A", "T43.612A", "T36.91XA", "T51.0X1A", "T54.91XA", "T58.01XA",
    "Poisoning by acetaminophen, accidental, without complications (T39.1X1A)",
])
def test_toxicology_text_and_poisoning_codes_select_new_phrase_once(diagnosis):
    sheet = make_sheet(diagnosis)
    result = generate_note(sheet)
    assert result["selected_plan_tokens"] == ["@ACKZTOXIDROME@"]
    assert toxidrome_evidence(sheet)
    assert "ACKZACUTEPOISONING" not in result["text"]


@pytest.mark.parametrize("diagnosis", [
    "No overdose", "Overdose ruled out", "History of overdose", "Family history:\nOverdose",
    "T39.1X5A", "T39.1X6A", "T39.1X1S", "T54.91XS", "T39.1",
    "Acetaminophen poisoning, sequela", "Food poisoning", "Negative toxicology screen",
    "No acetaminophen poisoning (T39.1X1A)",
])
def test_noncurrent_or_nonpoisoning_evidence_does_not_activate_toxicology(diagnosis):
    sheet = make_sheet(diagnosis)
    assert not toxidrome_evidence(sheet)
    assert "@ACKZTOXIDROME@" not in tokens(sheet)


def test_current_overdose_still_qualifies_with_a_separate_old_overdose():
    sheet = make_sheet("History of overdose\nCurrent acetaminophen overdose")
    assert toxidrome_evidence(sheet) == ["Current acetaminophen overdose"]
    assert tokens(sheet) == ["@ACKZTOXIDROME@"]


@pytest.mark.parametrize("diagnosis", [
    "Epidural hematoma", "Subdural hemorrhage", "Nontraumatic subarachnoid hemorrhage",
    "Intraparenchymal hemorrhage", "Intracerebral hemorrhage", "Brain hemorrhage",
    "Cerebral contusion", "TBI", "I60.9", "I61.9", "I62.00", "S06.5X0A", "P52.0",
    "Traumatic brain injury without loss of consciousness (S06.9X0A)",
    "Epidural hemorrhage without loss of consciousness (S06.4X0A)",
    "Unspecified intracranial injury without loss of consciousness (S06.9X0A)",
])
def test_brain_hemorrhage_scope_is_not_silently_limited_to_trauma(diagnosis):
    sheet = make_sheet(diagnosis)
    result = generate_note(sheet)
    assert "@ACKZTBI@" in result["selected_plan_tokens"]
    if diagnosis.startswith("Nontraumatic") or diagnosis.startswith("I6"):
        assert result["neuro_variant"] != "tbi"


@pytest.mark.parametrize("diagnosis", [
    "No intracranial hemorrhage", "History of subdural hematoma", "Epidural hematoma ruled out",
    "S06.5X0S", "GI hemorrhage", "Epidural catheter",
    "Spinal epidural hematoma", "Cervical epidural hematoma", "Thoracic subdural hemorrhage",
    "Epidural hematoma of spinal cord", "Hemorrhagic contusion of liver",
    "No traumatic brain injury (S06.9X0A)",
])
def test_nonbrain_or_excluded_hemorrhage_does_not_trigger_tbi(diagnosis):
    assert "@ACKZTBI@" not in tokens(make_sheet(diagnosis))


def test_explicit_intracranial_hematoma_is_retained_with_a_separate_spinal_injury():
    assert "@ACKZTBI@" in tokens(make_sheet("Intracranial epidural hematoma with spinal fracture"))


@pytest.mark.parametrize("diagnosis", [
    "Nonaccidental trauma", "Non-accidental trauma", "Non accidental injury", "NAT",
    "Suspected child physical abuse", "Abusive head trauma", "Shaken infant syndrome",
    "T74.12XA", "T76.12XA", "T76.02XA", "T74.4XXA", "T74.52XA",
])
def test_child_abuse_or_nat_adds_exact_phrase(diagnosis):
    result = generate_note(make_sheet(diagnosis))
    assert "@ACKZNAT@" in result["selected_plan_tokens"]
    if "Suspected" in diagnosis or diagnosis.startswith("T76"):
        row = next(row for row in result["suggestions"] if row["id"] == "nat")
        assert any("Uncertain diagnosis" in reason for reason in row["reasons"])


@pytest.mark.parametrize("diagnosis", [
    "No nonaccidental trauma", "No accidental trauma", "Child abuse ruled out",
    "History of child abuse", "T74.12XS", "T74.11XA", "Z04.72", "Z04.42",
])
def test_negative_historical_adult_and_ruled_out_abuse_codes_do_not_trigger_nat(diagnosis):
    assert "@ACKZNAT@" not in tokens(make_sheet(diagnosis))


def test_nat_and_brain_hemorrhage_both_appear_without_duplication():
    assert tokens(make_sheet("Suspected child abuse T76.12XA\nEpidural hematoma\nNAT")) == ["@ACKZTBI@", "@ACKZNAT@"]


@pytest.mark.parametrize("diagnosis,component,value,phrase", [
    ("Hypokalemia E87.6", "K", "2.9 (L)", "ACKZHYPOKALEMIA"),
    ("E87.1", "NA", "130 (L)", "ACKZHYPONATREMIA"),
    ("E83.51", "CALCIUM", "7.0 (L)", "ACKZHYPOCALCEMIA"),
    ("E83.42", "MG", "1.0 (L)", "ACKZHYPOMAGNESEMIA"),
    ("E83.39", "PHOS", "1.5 (L)", "ACKZHYPOPHOSPHATEMIA"),
    ("E87.5", "K", "6.5 (H)", "ACKZHYPERKALEMIA"),
    ("E87.0", "NA", "150 (H)", "ACKZHYPERNATREMIA"),
])
def test_corresponding_laboratory_evidence_is_required_for_electrolyte_codes(diagnosis, component, value, phrase):
    unsupported = make_sheet(diagnosis)
    assert "@" + phrase + "@" not in tokens(unsupported)
    sheet = make_sheet(diagnosis, labs=[(component, value)])
    assert "@" + phrase + "@" in tokens(sheet)
    assert electrolyte_diagnosis_ids(diagnosis) <= electrolyte_supported_ids(sheet)


def test_unrelated_or_opposite_direction_abnormality_does_not_validate_a_code():
    result = tokens(make_sheet("Hypokalemia E87.6", labs=[("K", "6.5 (H)"), ("NA", "130 (L)")]))
    assert "@ACKZHYPOKALEMIA@" not in result
    assert "@ACKZHYPERKALEMIA@" in result and "@ACKZHYPONATREMIA@" in result


@pytest.mark.parametrize("diagnosis,drug,route,component,key", [
    ("E83.51", "Calcium chloride infusion", "Intravenous", "CALCIUM", "hypocalcemia"),
    ("E87.6", "Potassium chloride", "Oral", "K", "hypokalemia"),
    ("E87.1", "Sodium chloride oral solution", "Per G Tube", "NA", "hyponatremia"),
    ("E83.42", "Magnesium sulfate", "Intravenous", "MG", "hypomagnesemia"),
    ("E83.39", "Sodium phosphate", "Intravenous", "PHOS", "hypophosphatemia"),
])
def test_targeted_supplementation_keeps_supported_diagnosis_with_normal_lab(diagnosis, drug, route, component, key):
    sheet = make_sheet(diagnosis, orders=[(drug, route, "Continuous" if "infusion" in drug else "q12h")], labs=[(component, "4.0")])
    assert key in electrolyte_supported_ids(sheet)
    assert "@ACKZ" + key.upper() + "@" in tokens(sheet)


@pytest.mark.parametrize("name", [
    "Potassium chloride 20 mEq in sodium chloride 0.9 % 1000 mL infusion",
    "Dextrose 5 % and sodium chloride 0.45 % with potassium chloride 20 mEq infusion",
    "Pediatric 2-in-1 PN (Continuous) potassium chloride",
])
def test_routine_fluid_and_pn_electrolytes_do_not_validate_hypokalemia(name):
    sheet = make_sheet("Hypokalemia E87.6", orders=[(name, "Intravenous", "Continuous")])
    assert "hypokalemia" not in electrolyte_supported_ids(sheet)
    assert "@ACKZHYPOKALEMIA@" not in tokens(sheet)


def test_stopped_supplement_and_normal_lab_suppress_electrolyte_plan():
    sheet = make_sheet("Hypocalcemia E83.51", orders=[("[Stopped] Calcium chloride infusion", "Intravenous", "Continuous")], labs=[("CALCIUM", "9.5")])
    assert "@ACKZHYPOCALCEMIA@" not in tokens(sheet)


@pytest.mark.parametrize("name,route", [("Heparin flush", "Intravenous"), ("Heparin lock flush (PF)", "Intracatheter"), ("Heparin", "Catheter flush")])
@pytest.mark.parametrize("mapped", [False, True])
def test_heparin_flush_cannot_trigger_occlusion_phrase_even_with_old_saved_mapping(name, route, mapped):
    sheet = make_sheet(orders=[(name, route, "q8h")])
    if mapped:
        sheet["medications"][0]["category_path"] = {
            "id": "custom:old-heparin", "name": "At risk for central venous catheter occlusion",
            "section": "Hematology", "parent_id": "", "parent_name": "", "order": 100, "parent_order": 100,
        }
    before = deepcopy(sheet)
    result = generate_note(sheet)
    assert "@ACKZATRISKFORCENTRALVENOUSCATHETEROCCLUSION@" not in result["selected_plan_tokens"]
    assert "Heparin" in result["text"]
    assert sheet == before


def test_flush_exclusion_does_not_block_a_separate_documented_occlusion_risk():
    sheet = make_sheet("At risk for central venous catheter occlusion", orders=[("Heparin flush", "Intravenous", "q8h")])
    assert "@ACKZATRISKFORCENTRALVENOUSCATHETEROCCLUSION@" in tokens(sheet)
    systemic = make_sheet(orders=[("Heparin infusion", "Intravenous", "Continuous")])
    assert "@ACKZATRISKFORDEEPVEINTHROMBOSIS@" in tokens(systemic)


@pytest.mark.parametrize("phrase_style,expected", [("at", "@ACKZMETABOLICACIDOSIS@"), ("dot", ".ACKZMETABOLICACIDOSIS")])
@pytest.mark.parametrize("note_type", ["progress", "attestation"])
def test_low_co2_uses_confirmed_general_acidosis_phrase_without_configuration(phrase_style, expected, note_type):
    sheet = make_sheet(labs=[("CO2", "14 (L)")])
    result = generate_note(sheet, phrase_style=phrase_style, note_type=note_type)
    assert result["selected_plan_tokens"] == [expected]
    footer = "@ACKZCRITICALCARETIME@" if phrase_style == "at" else ".ACKZCRITICALCARETIME"
    assert result["text"].endswith("PLAN\n" + expected + "\n" + footer + "\n")
    assert not any("require a documented cause" in warning for warning in result["warnings"])
    assert not any("Enter the exact general metabolic acidosis" in warning for warning in result["warnings"])
    entry = next(row for row in get_phrase_catalog() if row["id"] == "metabolic_acidosis")
    assert entry["phrase"] == "ACKZMETABOLICACIDOSIS" and entry["verified"] is True
    configured = generate_note(sheet, phrase_overrides={"metabolic_acidosis": "@confirmedAcidosisName@"})
    assert configured["selected_plan_tokens"] == ["@CONFIRMEDACIDOSISNAME@"]
    assert not any("exact general metabolic acidosis" in warning for warning in configured["warnings"])
    assert tokens(sheet, selected_ids=[]) == []


@pytest.mark.parametrize("value", ["24", "14 (H)", "Pending", "14 (L) hemolyzed"])
def test_low_co2_rule_requires_a_valid_low_finding(value):
    assert "@ACKZMETABOLICACIDOSIS@" not in tokens(make_sheet(labs=[("CO2", value)]))


def test_general_acidosis_does_not_duplicate_a_documented_specific_acidosis_plan():
    sheet = make_sheet("Metabolic acidosis due to shock", labs=[("CO2", "14 (L)")])
    assert tokens(sheet) == ["@ACKZMETABOLICACIDOSISSHOCK@"]


@pytest.mark.parametrize("name,route", [
    ("Tobramycin", "Nebulization"), ("TOBI", "Inhalation"), ("Tobramycin nebulizer solution", ""),
    ("Tobramycin", "Respiratory Tract"), ("Bethkis inhalation solution", "Inhalation"),
])
def test_inhaled_tobramycin_is_prophylaxis_and_not_a_sepsis_medication_trigger(name, route):
    sheet = make_sheet(orders=[(name, route, "BID")])
    sheet["medications"][0]["category_path"] = target_snapshot("group:antibiotic", default_categories())
    assert tokens(sheet) == ["@ACKZCHRPSEUDOMONASCOLON@"]
    sheet["fields"]["Diagnoses"] = "Sepsis"
    assert "@ACKZSEPSIS@" in tokens(sheet)


@pytest.mark.parametrize("name,route", [
    ("Tobramycin", "Intravenous"), ("Tobramycin ophthalmic solution", "Both Eyes"),
    ("Tobramycin", ""), ("TOBI", "Intravenous"),
])
def test_other_tobramycin_routes_do_not_activate_colonization(name, route):
    assert "@ACKZCHRPSEUDOMONASCOLON@" not in tokens(make_sheet(orders=[(name, route, "q12h")]))


def test_all_generated_plan_phrase_identifiers_are_uppercase_without_changing_epic_fields():
    sheet = make_sheet("NAT\nOverdose\nSubdural hemorrhage", orders=[("Tobramycin", "Nebulization", "BID")])
    result = generate_note(sheet, phrase_overrides={"chronic_pseudomonas_colonization": "@ACKZChrPseudomonasColon@"})
    assert all(token == token.upper() for token in result["selected_plan_tokens"])
    assert "@age@" in result["text"] and "{overnightevents:45212}" in result["text"]


@pytest.mark.parametrize("diagnosis", ["Hypokalemia", "Hypokalemia (E87.6)", "E87.6", "2. Hypokalemia - E87.6", "Acute hypokalemia (ICD-10-CM: E87.6)"])
def test_handoff_filters_only_unsupported_standalone_electrolytes(diagnosis):
    sheet = make_sheet(diagnosis + "\nSepsis", labs=[("K", "4.0"), ("CALCIUM", "7.0 (L)")])
    before = deepcopy(sheet)
    assert filtered_electrolyte_diagnoses(sheet, sheet["fields"]["Diagnoses"]) == "Sepsis"
    assert sheet == before


@pytest.mark.parametrize("orders,labs", [
    ([], [("K", "2.9 (L)")]),
    ([("Potassium chloride", "Oral", "q12h")], [("K", "4.0")]),
])
def test_handoff_retains_corresponding_abnormality_or_targeted_supplement(orders, labs):
    sheet = make_sheet("Hypokalemia (E87.6)", orders=orders, labs=labs)
    assert filtered_electrolyte_diagnoses(sheet, sheet["fields"]["Diagnoses"]) == sheet["fields"]["Diagnoses"]


@pytest.mark.parametrize("line", [
    "Sepsis with hypokalemia", "Hypokalemia and sepsis", "Hypokalemia due to diuretics",
    "Hypokalemia (E87.6), acute kidney injury (N17.9)", "No hypokalemia", "History of hypokalemia",
])
def test_handoff_preserves_mixed_diagnoses_narrative_and_qualifiers(line):
    sheet = make_sheet(line)
    assert filtered_electrolyte_diagnoses(sheet, line) == line


def test_handoff_keeps_a_mixed_electrolyte_line_if_one_condition_is_supported():
    line = "Hypokalemia / hypocalcemia"
    sheet = make_sheet(line, labs=[("CALCIUM", "7.0 (L)")])
    assert filtered_electrolyte_diagnoses(sheet, line) == line
    assert filtered_electrolyte_diagnoses(make_sheet(line), line) == ""
