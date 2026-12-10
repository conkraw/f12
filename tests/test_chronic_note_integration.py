"""Synthetic chronic-plan integration through review, saved sources, and Word."""
from copy import deepcopy
from io import BytesIO
import json
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from chronic_diagnoses import CHRONIC_PHRASE_CATALOG
from importing import import_replacement
from medications import parse_medications
from models import new_sheet, new_vault, save_sheet_in, validate_vault
from note_generator import generate_note, get_phrase_catalog
from note_settings import normalize_note_settings
import note_utility
from note_utility import (
    DRAFT_KEY, REVOKE_KEY, SELECTION_KEY, create_note_draft, draft_matches,
    note_download, source_signature,
)
from note_word import render_note_docx


# Independent transcription of the user's confirmed names, paired with plain
# synthetic diagnoses. No actual handoff or external test fixture is required.
CONFIRMED_CASES = tuple(line.split("|", 1) for line in """
ACKZDIGEORGESYNDROME|DiGeorge syndrome
ACKZCHARGESYNDROME|CHARGE syndrome
ACKZNOONANSYNDROME|Noonan syndrome
ACKZWILLIAMSSYNDROME|Williams syndrome
ACKZPRADERWILLISYNDROME|Prader-Willi syndrome
ACKZANGELMANSYNDROME|Angelman syndrome
ACKZRETTSYNDROME|Rett syndrome
ACKZCORNELIADELANGESYNDROME|Cornelia de Lange syndrome
ACKZ1P36DELETIONSYNDROME|1p36 deletion syndrome
ACKZTUBEROUSSCLEROSIS|Tuberous sclerosis
ACKZACHONDROPLASIA|Achondroplasia
ACKZOSTEOGENESISIMPERFECTA|Osteogenesis imperfecta
ACKZSTATICENCEPHALOPATHY|Static encephalopathy
ACKZGLOBALDEVELOPMENTALDELAY|Global developmental delay
ACKZAUTISMSPECTRUMDISORDER|Autism spectrum disorder
ACKZSPINALMUSCULARATROPHY|Spinal muscular atrophy
ACKZDUCHENNEMUSCULARDYSTROPHY|Duchenne muscular dystrophy
ACKZCONGENITALMYOPATHY|Congenital myopathy
ACKZMITOCHONDRIALDISEASE|Mitochondrial disease
ACKZHYDROCEPHALUS|Hydrocephalus
ACKZMYELOMENINGOCELE|Myelomeningocele
ACKZNEUROMUSCULARSCOLIOSIS|Neuromuscular scoliosis
ACKZASTHMA|Asthma
ACKZOBSTRUCTIVESLEEPAPNEA|Obstructive sleep apnea
ACKZCHRONICRESPIRATORYFAILURE|Chronic respiratory failure
ACKZCHRONICASPIRATION|Chronic aspiration
ACKZCYSTICFIBROSIS|Cystic fibrosis
ACKZPRIMARYCILIARYDYSKINESIA|Primary ciliary dyskinesia
ACKZTETRALOGYOFFALLOT|Tetralogy of Fallot
ACKZSINGLEVENTRICLE|Single ventricle
ACKZFONTANPHYSIOLOGY|Fontan physiology
ACKZHETEROTAXYSYNDROME|Heterotaxy syndrome
ACKZCARDIOMYOPATHY|Cardiomyopathy
ACKZGASTROSTOMYDEPENDENCE|Gastrostomy dependence
ACKZGASTROJEJUNOSTOMYDEPENDENCE|Gastrojejunostomy dependence
ACKZGERD|Gastroesophageal reflux disease
ACKZSHORTBOWELSYNDROME|Short bowel syndrome
ACKZPARENTERALNUTRITIONDEPENDENCE|Parenteral nutrition dependence
ACKZHIRSCHSPRUNGSDISEASE|Hirschsprung's disease
ACKZNEUROGENICBOWEL|Neurogenic bowel
ACKZCHRONICKIDNEYDISEASE|Chronic kidney disease
ACKZENDSTAGERENALDISEASE|End-stage renal disease
ACKZNEUROGENICBLADDER|Neurogenic bladder
ACKZHYPOPITUITARISM|Hypopituitarism
ACKZTYPE1DIABETES|Type 1 diabetes mellitus
ACKZCONGENITALADRENALHYPERPLASIA|Congenital adrenal hyperplasia
ACKZSICKLECELLDISEASE|Sickle cell disease
ACKZPRIMARYIMMUNODEFICIENCY|Primary immunodeficiency
ACKZASPLENIA|Asplenia
ACKZHEMOPHILIA|Hemophilia
ACKZKIDNEYTRANSPLANTSTATUS|Kidney transplant status
ACKZHEMATOPOIETICSTEMCELLTRANSPLANTSTATUS|Hematopoietic stem cell transplant status
""".strip().splitlines())
CONFIRMED_NAMES = frozenset(name for name, _ in CONFIRMED_CASES)
LEGACY_ORDER = tuple("""
agitation_intubated agitation_nonintubated acute_pain opioid_dependence
benzodiazepine_dependence delirium insomnia seizure_risk status_epilepticus
encephalopathy tbi nat metachromatic_leukodystrophy toxidrome acute_poisoning
central_diabetes_insipidus siadh exposure_keratopathy pressure_injury_risk
prematurity trisomy13 trisomy18 trisomy21
acute_hypoxemic_invasive acute_hypoxemic_noninvasive pards status_asthmaticus
croup tracheobronchomalacia tracheostomy upper_airway_edema chylous_effusion
pleural_effusion_empyema pneumothorax pulmonary_hypertension
metabolic_acidosis_respiratory_distress viral_bronchiolitis
hlhs arrhythmia supraventricular_tachycardia prolonged_qt heart_failure
post_cardiac_arrest_syndrome ecls_status hypertension medication_hypotension
cardiogenic_shock hypovolemic_shock hemorrhagic_shock neurogenic_shock
anaphylactic_shock adrenal_insufficiency metabolic_acidosis_shock
malnutrition_risk hypoalbuminemia refeeding_risk dysphagia gastric_ulcer_risk
constipation upper_gi_bleeding acute_renal_failure metabolic_acidosis
acute_liver_failure transaminitis rhabdomyolysis hyperkalemia hypokalemia
hypernatremia hyponatremia hypocalcemia hypomagnesemia hypophosphatemia
hypoglycemia stress_hyperglycemia diabetic_ketoacidosis hypothyroidism
anemia thrombocytopenia coagulopathy disseminated_intravascular_coagulation
neutropenia lymphopenia deep_vein_thrombosis dvt_risk central_line_occlusion_risk
sepsis septic_shock bacterial_pneumonia bacterial_meningitis
chronic_pseudomonas_colonization febrile_neutropenia fungal_infection_risk
pneumocystis_risk varicella_risk herpes_simplex_encephalitis adenovirus covid19
influenza parainfluenza rhinovirus rsv
""".split())
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def sheet_with(diagnoses=""):
    sheet = new_sheet("R9001")
    sheet["fields"]["Diagnoses"] = diagnoses
    return sheet


def by_id(result):
    return {item["id"]: item for item in result["suggestions"]}


def selected(result):
    return {item["id"] for item in result["suggestions"] if item["selected"]}


def package(data):
    with ZipFile(BytesIO(data)) as archive:
        if archive.testzip() is not None:
            raise AssertionError("The generated Word package is corrupt")
        return {name: archive.read(name) for name in archive.namelist()}


def paragraph_text(node):
    return "".join(child.text or "" for child in node.iter(W + "t"))


def without_generated_plan_paragraphs(document, tokens):
    root = ET.fromstring(document)
    body = root.find(W + "body")
    for child in list(body):
        if child.tag == W + "p" and paragraph_text(child) in tokens:
            body.remove(child)
    return ET.tostring(root)


def block(letter, content):
    marker = letter * 8
    return marker + "\n" + content + "\n" + marker


class ChronicNoteIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = get_phrase_catalog()
        cls.new_rows = [row for row in cls.catalog if row["phrase"] in CONFIRMED_NAMES]
        cls.ids_by_phrase = {row["phrase"]: row["id"] for row in cls.new_rows}
        cls.new_ids = {row["id"] for row in cls.new_rows}

    def test_exact_catalog_names_unique_ids_and_existing_relative_order(self):
        self.assertEqual(len(CONFIRMED_NAMES), 52)
        self.assertEqual({row["phrase"] for row in CHRONIC_PHRASE_CATALOG}, CONFIRMED_NAMES)
        self.assertEqual(len(CHRONIC_PHRASE_CATALOG), 52)
        self.assertEqual(len(self.catalog), 153)
        self.assertEqual(len({row["id"] for row in self.catalog}), len(self.catalog))
        self.assertEqual(len({row["phrase"] for row in self.catalog}), len(self.catalog))
        self.assertTrue(all(row["verified"] for row in self.new_rows))
        self.assertEqual(tuple(row["id"] for row in self.catalog if row["id"] not in self.new_ids), LEGACY_ORDER)
        independent = get_phrase_catalog()
        independent[0]["label"] = "Synthetic changed label"
        self.assertNotEqual(get_phrase_catalog()[0]["label"], independent[0]["label"])

    def test_each_confirmed_diagnosis_reaches_the_automatic_plan_once(self):
        for phrase, diagnosis in CONFIRMED_CASES:
            with self.subTest(phrase=phrase):
                sheet = sheet_with(diagnosis)
                before = deepcopy(sheet)
                result = generate_note(sheet)
                self.assertIn(self.ids_by_phrase[phrase], selected(result))
                self.assertEqual(result["selected_plan_tokens"].count("@" + phrase + "@"), 1)
                self.assertEqual(result["text"].count("@" + phrase + "@"), 1)
                self.assertEqual(sheet, before)

    def test_viral_plans_remain_adjacent_at_the_end_after_new_catalog_entries(self):
        viral = ("adenovirus", "covid19", "influenza", "parainfluenza", "rhinovirus", "rsv")
        self.assertEqual(tuple(row["id"] for row in self.catalog[-len(viral):]), viral)
        result = generate_note(sheet_with(), selected_ids=self.new_ids | set(viral))
        self.assertEqual(tuple(row["id"] for row in result["suggestions"][-len(viral):]), viral)
        phrases = {row["id"]: row["phrase"] for row in self.catalog}
        self.assertEqual(result["selected_plan_tokens"][-len(viral):],
                         ["@" + phrases[key] + "@" for key in viral])

    def test_manual_all_new_plans_keep_both_reference_styles_and_word_formatting(self):
        sheet = sheet_with("Synthetic handoff for explicit plan review")
        before = deepcopy(sheet)
        for note_type in ("progress", "attestation"):
            for style in ("at", "dot"):
                with self.subTest(note_type=note_type, style=style):
                    empty = generate_note(sheet, selected_ids=[], phrase_style=style, note_type=note_type)
                    result = generate_note(sheet, selected_ids=self.new_ids, phrase_style=style, note_type=note_type)
                    self.assertEqual(selected(result), self.new_ids)
                    expected = {"@" + name + "@" if style == "at" else "." + name for name in CONFIRMED_NAMES}
                    self.assertEqual(set(result["selected_plan_tokens"]), expected)
                    self.assertEqual(len(result["selected_plan_tokens"]), 52)
                    original = package(render_note_docx(empty, note_type=note_type))
                    rendered = package(render_note_docx(result, note_type=note_type))
                    self.assertEqual(set(original), set(rendered))
                    for name in original:
                        if name != "word/document.xml":
                            self.assertEqual(original[name], rendered[name], name)
                    xml = ET.fromstring(rendered["word/document.xml"])
                    paragraphs = [paragraph_text(node) for node in xml.iter(W + "p")]
                    footer = "@ACKZCRITICALCARETIME@" if style == "at" else ".ACKZCRITICALCARETIME"
                    for token in expected:
                        self.assertEqual(paragraphs.count(token), 1, token)
                        self.assertEqual(result["text"].count(token), 1, token)
                    self.assertEqual(paragraphs.count(footer), 1)
                    removed = expected | {footer}
                    self.assertEqual(
                        without_generated_plan_paragraphs(original["word/document.xml"], removed),
                        without_generated_plan_paragraphs(rendered["word/document.xml"], removed),
                    )
        self.assertEqual(sheet, before)

    def test_duplicate_diagnoses_and_configured_source_produce_one_plan(self):
        sheet = sheet_with("DiGeorge syndrome\nDiGeorge syndrome")
        sheet["fields"]["Neurologic"] = "DiGeorge syndrome"
        settings = {"diagnoses_destination": "Neurologic"}
        before = deepcopy((sheet, settings))
        result = generate_note(sheet, settings=settings)
        key = self.ids_by_phrase["ACKZDIGEORGESYNDROME"]
        self.assertEqual(sum(row["id"] == key for row in result["suggestions"]), 1)
        self.assertEqual(result["selected_plan_tokens"].count("@ACKZDIGEORGESYNDROME@"), 1)
        sheet["fields"]["Diagnoses"] = ""
        self.assertIn(key, selected(generate_note(sheet, settings=settings)))
        sheet["fields"]["Diagnoses"] = before[0]["fields"]["Diagnoses"]
        self.assertEqual((sheet, settings), before)

    def test_nursing_tube_import_paths_roundtrip_into_the_plan(self):
        cases = (
            ("u", "Gastrostomy 12/01/2020 14 Fr - Status: Clamped", "gastrostomy_dependence"),
            ("t", "Feeding Method: GJ", "gastrojejunostomy_dependence"),
            ("ab", "Dietary Orders:\nInfant tube feeding\nRoute: Gastrostomy tube", "gastrostomy_dependence"),
            ("ab", "Dietary Orders:\nInfant tube feeding\nRoute: GJ gastric port", "gastrojejunostomy_dependence"),
        )
        for letter, content, expected in cases:
            with self.subTest(source=letter, expected=expected):
                result = import_replacement("R9001", block(letter, content), new_vault()["settings"])
                self.assertIsNotNone(result.sheet)
                self.assertFalse(result.errors)
                before = deepcopy(result.sheet)
                restored = json.loads(json.dumps(save_sheet_in(new_vault(), result.sheet)))
                validate_vault(restored)
                note = generate_note(restored["rooms"]["R9001"])
                self.assertIn(expected, selected(note))
                self.assertEqual(sum(row["id"] == expected for row in note["suggestions"]), 1)
                self.assertEqual(result.sheet, before)

    def test_diagnosis_and_nursing_tube_evidence_deduplicate(self):
        source = "\n".join((
            block("a", "Diagnoses:\nGastrostomy dependence"),
            block("u", "Gastrostomy 12/01/2020 14 Fr - Status: Clamped"),
            block("t", "Feeding Method: GT"),
            block("ab", "Dietary Orders:\nInfant tube feeding\nRoute: Gastrostomy tube"),
        ))
        imported = import_replacement("R9001", source, new_vault()["settings"])
        self.assertIsNotNone(imported.sheet)
        self.assertFalse(imported.errors)
        result = generate_note(imported.sheet)
        self.assertEqual(sum(row["id"] == "gastrostomy_dependence" for row in result["suggestions"]), 1)
        self.assertEqual(result["selected_plan_tokens"].count("@ACKZGASTROSTOMYDEPENDENCE@"), 1)

    def test_specific_defaults_remain_manually_selectable(self):
        pairs = (
            ("Chronic kidney disease\nEnd-stage renal disease", "chronic_kidney_disease", "end_stage_renal_disease"),
            ("Gastrostomy dependence\nGastrojejunostomy dependence", "gastrostomy_dependence", "gastrojejunostomy_dependence"),
        )
        for diagnosis, broader, specific in pairs:
            with self.subTest(specific=specific):
                sheet = sheet_with(diagnosis)
                automatic = generate_note(sheet)
                self.assertIn(specific, selected(automatic))
                self.assertIn(broader, by_id(automatic))
                self.assertNotIn(broader, selected(automatic))
                explicit = generate_note(sheet, selected_ids=[broader, specific])
                self.assertEqual(selected(explicit), {broader, specific})
                self.assertFalse(selected(generate_note(sheet, selected_ids=[])))

    def test_uncertain_specific_condition_does_not_replace_confirmed_broader_plan(self):
        result = generate_note(sheet_with("Gastrostomy dependence\nPossible gastrojejunostomy dependence"))
        self.assertIn("gastrostomy_dependence", selected(result))
        self.assertIn("gastrojejunostomy_dependence", by_id(result))
        self.assertNotIn("gastrojejunostomy_dependence", selected(result))

    def test_static_encephalopathy_does_not_duplicate_same_mention(self):
        result = generate_note(sheet_with("Static encephalopathy"))
        self.assertIn("static_encephalopathy", selected(result))
        self.assertNotIn("encephalopathy", by_id(result))
        separate = generate_note(sheet_with("Static encephalopathy\nAcute encephalopathy"))
        self.assertTrue({"static_encephalopathy", "encephalopathy"} <= selected(separate))

    def test_sickle_cell_anemia_does_not_duplicate_same_mention(self):
        result = generate_note(sheet_with("Sickle cell anemia"))
        self.assertIn("sickle_cell_disease", selected(result))
        self.assertNotIn("anemia", by_id(result))
        separate = generate_note(sheet_with("Sickle cell anemia\nIron deficiency anemia"))
        self.assertTrue({"sickle_cell_disease", "anemia"} <= selected(separate))

    def test_new_custom_medication_categories_alone_do_not_establish_conditions(self):
        rows = []
        for index, row in enumerate(self.new_rows):
            source = "Medications:\n" + "\t".join(("Synthetic agent " + str(index), "1 mg", "Oral", "Daily", "", "", ""))
            parsed = parse_medications(source)
            self.assertFalse(parsed.error)
            medication = parsed.rows[0]
            medication["section"] = row["system"]
            medication["category_path"] = {
                "id": "custom:synthetic" + str(index), "name": row["label"], "section": row["system"],
                "parent_id": "", "parent_name": "", "order": index, "parent_order": index,
            }
            rows.append(medication)
        sheet = sheet_with()
        sheet["medications"] = rows
        before = deepcopy(sheet)
        result = generate_note(sheet)
        self.assertFalse(self.new_ids & set(by_id(result)))
        self.assertEqual(sheet, before)

    def test_uncertain_review_can_be_explicitly_selected_and_deselected(self):
        sheet = sheet_with("Possible DiGeorge syndrome")
        before = deepcopy(sheet)
        key = self.ids_by_phrase["ACKZDIGEORGESYNDROME"]
        state = {}
        self.assertTrue(create_note_draft(state, sheet, authorize=lambda: True, settings={}))
        self.assertIn(key, by_id(state[DRAFT_KEY]["result"]))
        self.assertNotIn(key, state[SELECTION_KEY])
        first_event = state[REVOKE_KEY]
        old_download = note_download(state[DRAFT_KEY]["word_bytes"], revoked=first_event,
                                     expires_at=time.monotonic() + 100)
        self.assertTrue(create_note_draft(state, sheet, authorize=lambda: True, settings={}, selected_ids=[key]))
        self.assertEqual(state[SELECTION_KEY], [key])
        self.assertTrue(first_event.is_set())
        with self.assertRaises(ValueError):
            old_download()
        self.assertIn("@ACKZDIGEORGESYNDROME@", state[DRAFT_KEY]["result"]["text"])
        self.assertTrue(create_note_draft(state, sheet, authorize=lambda: True, settings={}, selected_ids=[]))
        self.assertEqual(state[SELECTION_KEY], [])
        self.assertNotIn("@ACKZDIGEORGESYNDROME@", state[DRAFT_KEY]["result"]["text"])
        self.assertEqual(sheet, before)

    def test_new_and_existing_phrase_overrides_survive_saved_settings(self):
        key = self.ids_by_phrase["ACKZDIGEORGESYNDROME"]
        options = normalize_note_settings({"phrase_style": "dot", "phrase_overrides": {
            "tbi": "ACKZSYNTHETICTBI", key: "ACKZSYNTHETICDIGEORGE",
        }})
        vault = new_vault()
        vault["settings"]["note_utility"] = options
        restored = json.loads(json.dumps(vault))
        validate_vault(restored)
        before = deepcopy(restored)
        result = generate_note(sheet_with(), selected_ids=["tbi", key], **options)
        self.assertEqual(set(result["selected_plan_tokens"]), {".ACKZSYNTHETICTBI", ".ACKZSYNTHETICDIGEORGE"})
        self.assertEqual(restored, before)

    def test_source_and_catalog_version_changes_invalidate_previous_draft(self):
        sheet = sheet_with("DiGeorge syndrome")
        state = {}
        self.assertTrue(create_note_draft(state, sheet, authorize=lambda: True, settings={}))
        draft = state[DRAFT_KEY]
        self.assertTrue(draft_matches(draft, sheet))
        changed = deepcopy(sheet)
        changed["fields"]["Diagnoses"] = "Noonan syndrome"
        self.assertFalse(draft_matches(draft, changed))
        unchanged = deepcopy(sheet)
        unchanged["updated_at"] = "2026-12-10T12:00:00+00:00"
        self.assertTrue(draft_matches(draft, unchanged))
        self.assertNotEqual(note_utility.NOTE_FORMAT_VERSION, "6.133")
        with patch.object(note_utility, "NOTE_FORMAT_VERSION", "before-chronic-catalog"):
            self.assertFalse(draft_matches(draft, sheet))
        self.assertEqual(source_signature(sheet), draft["source_signature"])


if __name__ == "__main__":
    unittest.main()
