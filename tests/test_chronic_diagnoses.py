"""Synthetic diagnosis names and assertion boundaries, with no patient data."""
from copy import deepcopy
import unittest

from chronic_diagnoses import (
    CHRONIC_PHRASE_CATALOG, chronic_diagnosis_records, chronic_match_spans,
)


CONFIRMED_PHRASES = set("""
ACKZDIGEORGESYNDROME ACKZCHARGESYNDROME ACKZNOONANSYNDROME
ACKZWILLIAMSSYNDROME ACKZPRADERWILLISYNDROME ACKZANGELMANSYNDROME
ACKZRETTSYNDROME ACKZCORNELIADELANGESYNDROME ACKZ1P36DELETIONSYNDROME
ACKZTUBEROUSSCLEROSIS ACKZACHONDROPLASIA ACKZOSTEOGENESISIMPERFECTA
ACKZSTATICENCEPHALOPATHY ACKZGLOBALDEVELOPMENTALDELAY ACKZAUTISMSPECTRUMDISORDER
ACKZSPINALMUSCULARATROPHY ACKZDUCHENNEMUSCULARDYSTROPHY ACKZCONGENITALMYOPATHY
ACKZMITOCHONDRIALDISEASE ACKZHYDROCEPHALUS ACKZMYELOMENINGOCELE
ACKZNEUROMUSCULARSCOLIOSIS ACKZASTHMA ACKZOBSTRUCTIVESLEEPAPNEA
ACKZCHRONICRESPIRATORYFAILURE ACKZCHRONICASPIRATION ACKZCYSTICFIBROSIS
ACKZPRIMARYCILIARYDYSKINESIA ACKZTETRALOGYOFFALLOT ACKZSINGLEVENTRICLE
ACKZFONTANPHYSIOLOGY ACKZHETEROTAXYSYNDROME ACKZCARDIOMYOPATHY
ACKZGASTROSTOMYDEPENDENCE ACKZGASTROJEJUNOSTOMYDEPENDENCE ACKZGERD
ACKZSHORTBOWELSYNDROME ACKZPARENTERALNUTRITIONDEPENDENCE ACKZHIRSCHSPRUNGSDISEASE
ACKZNEUROGENICBOWEL ACKZCHRONICKIDNEYDISEASE ACKZENDSTAGERENALDISEASE
ACKZNEUROGENICBLADDER ACKZHYPOPITUITARISM ACKZTYPE1DIABETES
ACKZCONGENITALADRENALHYPERPLASIA ACKZSICKLECELLDISEASE ACKZPRIMARYIMMUNODEFICIENCY
ACKZASPLENIA ACKZHEMOPHILIA ACKZKIDNEYTRANSPLANTSTATUS
ACKZHEMATOPOIETICSTEMCELLTRANSPLANTSTATUS
""".split())


def records(text, **changes):
    sheet = {"fields": {"Diagnoses": text}, "import_warnings": {}}
    sheet.update(changes)
    return chronic_diagnosis_records(sheet)


def states(text, key):
    return {row["state"] for row in records(text) if row["id"] == key}


def positive_ids(text):
    return {row["id"] for row in records(text) if row["state"] == "positive"}


class ChronicCatalogTests(unittest.TestCase):
    def test_all_and_only_the_52_user_confirmed_tokens(self):
        self.assertEqual(len(CHRONIC_PHRASE_CATALOG), 52)
        self.assertEqual(len({row["id"] for row in CHRONIC_PHRASE_CATALOG}), 52)
        self.assertEqual({row["phrase"] for row in CHRONIC_PHRASE_CATALOG}, CONFIRMED_PHRASES)
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertEqual(set(row), {"id", "label", "phrase", "verified", "system", "inline_plan"})
                self.assertIs(row["verified"], True)
                self.assertEqual(row["inline_plan"], "")
                self.assertIn(row["system"], {"Neurologic", "Respiratory", "Cardiovascular", "FEN / GI", "Hematology", "Infectious Disease"})

    def test_every_canonical_label_is_recognized(self):
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertEqual(states(row["label"], row["id"]), {"positive"})

    def test_every_canonical_label_respects_negation(self):
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertNotIn("positive", states("No " + row["label"], row["id"]))

    def test_every_canonical_label_retains_uncertainty(self):
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertEqual(states("Possible " + row["label"], row["id"]), {"uncertain"})

    def test_every_canonical_label_accepts_established_patient_history(self):
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertEqual(states("History of " + row["label"], row["id"]), {"positive"})

    def test_every_canonical_label_rejects_relative_history(self):
        for row in CHRONIC_PHRASE_CATALOG:
            with self.subTest(key=row["id"]):
                self.assertEqual(states("Family history of " + row["label"], row["id"]), {"risk"})


class ChronicAliasTests(unittest.TestCase):
    def test_verified_explicit_aliases(self):
        aliases = {
            "digeorge_syndrome": ("22q11.2 deletion syndrome", "velocardiofacial syndrome", "VCFS"),
            "charge_syndrome": ("CHARGE association", "Hall-Hittner syndrome"),
            "williams_syndrome": ("Williams-Beuren syndrome", "Williams–Beuren syndrome"),
            "prader_willi_syndrome": ("Prader Willi syndrome", "PWS"),
            "cornelia_de_lange_syndrome": ("CdLS", "Brachmann-de Lange syndrome"),
            "deletion_1p36_syndrome": ("Chromosome 1p36 deletion syndrome", "Monosomy 1p36 syndrome"),
            "tuberous_sclerosis": ("TSC", "Tuberous sclerosis complex"),
            "osteogenesis_imperfecta": ("Brittle bone disease",),
            "static_encephalopathy": ("Nonprogressive encephalopathy", "Non-progressive encephalopathy"),
            "global_developmental_delay": ("GDD",),
            "autism_spectrum_disorder": ("Autism", "Autistic disorder"),
            "spinal_muscular_atrophy": ("SMA type 1", "SMA type II", "5q SMA", "Werdnig-Hoffmann disease", "Kugelberg-Welander disease"),
            "duchenne_muscular_dystrophy": ("DMD", "Duchenne dystrophy"),
            "mitochondrial_disease": ("Mitochondrial cytopathy", "Mitochondrial myopathy", "Mitochondrial encephalomyopathy"),
            "myelomeningocele": ("Meningomyelocele", "Myelomeningocoele"),
            "obstructive_sleep_apnea": ("OSA", "Obstructive sleep apnoea"),
            "chronic_respiratory_failure": ("Chronic hypoxic respiratory failure", "Acute-on-chronic hypoxemic respiratory failure", "Chronic hypoxic and hypercapnic respiratory failure"),
            "chronic_aspiration": ("Recurrent pulmonary aspiration",),
            "cystic_fibrosis": ("CF",),
            "primary_ciliary_dyskinesia": ("PCD", "Kartagener syndrome"),
            "tetralogy_of_fallot": ("TOF", "Fallot's tetralogy"),
            "single_ventricle": ("Univentricular heart", "Single ventricle physiology"),
            "fontan_physiology": ("Fontan circulation", "s/p Fontan", "Status post Fontan completion"),
            "heterotaxy_syndrome": ("Situs ambiguus",),
            "cardiomyopathy": ("Dilated cardiomyopathy", "Hypertrophic cardiomyopathy"),
            "gerd": ("GERD", "GORD", "Gastro-oesophageal reflux disease"),
            "short_bowel_syndrome": ("Short gut syndrome",),
            "hirschsprung_disease": ("Hirschsprung's disease", "Hirschsprungs disease", "Aganglionic megacolon", "Congenital megacolon"),
            "chronic_kidney_disease": ("CKD", "CKD stage 3", "Chronic renal insufficiency"),
            "end_stage_renal_disease": ("ESRD", "ESKD", "End stage kidney failure"),
            "hypopituitarism": ("Panhypopituitarism", "Pituitary insufficiency"),
            "type1_diabetes": ("T1DM", "DM1", "Diabetes mellitus type I"),
            "congenital_adrenal_hyperplasia": ("CAH", "21-hydroxylase deficiency"),
            "primary_immunodeficiency": ("Primary immune deficiency disorder", "Inborn error of immunity"),
            "asplenia": ("Acquired absence of spleen", "Post splenectomy status", "s/p total splenectomy"),
            "hemophilia": ("Haemophilia B", "Christmas disease", "Congenital factor VIII deficiency"),
        }
        for key, values in aliases.items():
            for value in values:
                with self.subTest(key=key, alias=value):
                    self.assertIn(key, positive_ids(value))

    def test_common_sickle_disease_names_do_not_include_trait(self):
        key = "sickle_cell_disease"
        for name in ("Sickle cell anemia", "HbSS", "HbSC", "Hb-SS disease without crisis", "Hb-SC disease",
                     "Sickle-cell/Hb-C disease", "Sickle-cell thalassemia", "Hemoglobin S beta thalassemia disease"):
            with self.subTest(name=name):
                self.assertEqual(states(name, key), {"positive"})
        for name in ("Sickle cell trait", "HbAS", "Sickle cell disease carrier", "HbSS carrier", "SCD trait"):
            with self.subTest(name=name):
                self.assertNotIn(key, positive_ids(name))

    def test_ambiguous_acronyms_do_not_trigger(self):
        for text in ("ASD", "ASD secundum", "SMA", "SMA syndrome", "SMA stenosis", "SBS", "SBS -1",
                     "AS", "OI", "OI 12", "PID", "CRF", "TOF monitoring", "CF titer 1:8",
                     "DMD gene", "TSC1 mutation", "PCD assay"):
            with self.subTest(text=text):
                self.assertFalse(positive_ids(text))

    def test_related_conditions_and_treatments_are_not_synonyms(self):
        for text in ("Cerebral palsy", "Developmental delay", "ASD atrial septal defect", "Becker muscular dystrophy",
                     "MECP2 duplication", "CHD7 variant", "7q11.23 duplication", "Spina bifida occulta", "Ventriculomegaly",
                     "Acute respiratory failure", "Aspiration risk", "Single episode of aspiration", "Bronchiectasis",
                     "HLHS", "Bidirectional Glenn", "Short-term TPN", "On TPN", "Insulin dependent type 2 diabetes",
                     "Low factor VIII level", "Lymphopenia", "Heterotaxy with polysplenia", "Partial splenectomy"):
            with self.subTest(text=text):
                found = positive_ids(text)
                self.assertFalse(found - {"heterotaxy_syndrome"})

    def test_ckd_does_not_imply_esrd_and_acute_failure_does_not_imply_chronic(self):
        self.assertEqual(positive_ids("CKD stage 5"), {"chronic_kidney_disease"})
        self.assertFalse(positive_ids("Acute renal failure on dialysis"))
        self.assertFalse(positive_ids("Acute hypoxemic respiratory failure on a ventilator"))
        self.assertEqual(positive_ids("Single ventricle physiology"), {"single_ventricle"})


class ChronicAssertionTests(unittest.TestCase):
    def test_trailing_carrier_or_negation_after_alias_and_billing_annotations(self):
        cases = (
            ("Cystic fibrosis (CF) carrier", "cystic_fibrosis", "risk"),
            ("Duchenne muscular dystrophy (DMD) carrier", "duchenne_muscular_dystrophy", "risk"),
            ("Cystic fibrosis (CMS/HCC), carrier", "cystic_fibrosis", "risk"),
            ("Cystic fibrosis (E84.9) (CMS-HCC) ruled out", "cystic_fibrosis", "negative"),
            ("Asthma (J45.909) ruled out", "asthma", "negative"),
            ("DiGeorge syndrome / 22q11.2 deletion syndrome carrier", "digeorge_syndrome", "risk"),
            ("Cystic fibrosis carrier (CF)", "cystic_fibrosis", "risk"),
        )
        for text, key, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(states(text, key), {expected})

    def test_acronyms_with_epic_annotations_keep_their_qualifiers(self):
        for text, key in (("GERD (CMS/HCC)", "gerd"), ("T1DM (CMS-HCC)", "type1_diabetes"),
                          ("OSA (G47.33)", "obstructive_sleep_apnea"), ("CF [E84.9]", "cystic_fibrosis")):
            with self.subTest(text=text):
                self.assertEqual(states(text, key), {"positive"})
                self.assertEqual(states(text + " ruled out", key), {"negative"})
                self.assertEqual(states(text + " carrier", key), {"risk"})

    def test_rule_out_screening_and_gene_wording_never_become_positive(self):
        for text in ("Rule out cystic fibrosis", "R/O cystic fibrosis", "Evaluation for cystic fibrosis",
                     "Screened for cystic fibrosis", "Screen positive for cystic fibrosis", "Carrier of cystic fibrosis",
                     "Cystic fibrosis gene variant", "Cystic fibrosis not confirmed", "Non-cystic fibrosis bronchiectasis",
                     "Possible Duchenne muscular dystrophy", "Angelman syndrome testing", "Question of Noonan syndrome"):
            with self.subTest(text=text):
                self.assertFalse(positive_ids(text))

    def test_patient_history_header_resets_family_history_scope(self):
        for heading in ("Past medical history:", "Personal history:", "Patient problem list:", "PMH:"):
            with self.subTest(heading=heading):
                result = records("Family history:\nCHARGE syndrome\n" + heading + "\nAsthma")
                self.assertEqual({r["state"] for r in result if r["id"] == "charge_syndrome"}, {"risk"})
                self.assertEqual({r["state"] for r in result if r["id"] == "asthma"}, {"positive"})

    def test_family_context_after_diagnosis_covers_all_relatives(self):
        for after in ("in cousin", "in grandmother", "in uncle", "of the patient's father", "(maternal history)", "(paternal history)"):
            with self.subTest(after=after):
                self.assertEqual(states("Rett syndrome " + after, "rett_syndrome"), {"risk"})

    def test_explicit_patient_clause_can_follow_relative_history(self):
        self.assertEqual(states("Mother has asthma, patient has asthma", "asthma"), {"risk", "positive"})
        self.assertEqual(states("Family history of asthma\nPatient: \nAsthma", "asthma"), {"risk", "positive"})

    def test_unrelated_without_clause_does_not_negate_next_condition(self):
        for text in ("Asthma without status asthmaticus and chronic kidney disease", "CKD without anemia and asthma"):
            with self.subTest(text=text):
                self.assertEqual(positive_ids(text), {"asthma", "chronic_kidney_disease"})
        self.assertEqual(states("No asthma or chronic kidney disease", "chronic_kidney_disease"), {"negative"})

    def test_conflicting_source_statements_are_retained_for_review(self):
        self.assertEqual(states("Known asthma\nNo asthma", "asthma"), {"positive", "negative"})
        self.assertEqual(states("Asthma resolved\nAsthma", "asthma"), {"positive", "history"})

    def test_bounded_matches_preserve_original_spans(self):
        text = "Known static encephalopathy and separate acute encephalopathy"
        found = chronic_match_spans("static_encephalopathy", text)
        self.assertEqual(len(found), 1)
        self.assertEqual(text[found[0].start():found[0].end()], "static encephalopathy")
        self.assertFalse(chronic_match_spans("asthma", "asthmatic bronchitis"))
        self.assertFalse(chronic_match_spans("achondroplasia", "hypochondroplasia"))
        self.assertEqual(chronic_match_spans("unknown", text), [])


class ChronicStatusTests(unittest.TestCase):
    def test_documented_current_tube_status_and_feeding_names(self):
        cases = {
            "gastrostomy_dependence": ("Gastrostomy status", "Gastrostomy tube in place", "G-tube feedings",
                                      "Feeding by G-tube", "Presence of gastrostomy", "GT dependence"),
            "gastrojejunostomy_dependence": ("Gastrojejunostomy status", "GJ tube status", "GJ dependence",
                                            "GJ status", "Feeding via GJ gastric port", "PEG-J dependence"),
        }
        for key, names in cases.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(states(name, key), {"positive"})

    def test_tube_negative_removed_and_planned_words_can_contradict_nursing_data(self):
        cases = (
            ("No G-tube", "gastrostomy_dependence", "negative"),
            ("No GJ dependence", "gastrojejunostomy_dependence", "negative"),
            ("GJ tube removed", "gastrojejunostomy_dependence", "history"),
            ("GJ dependence resolved", "gastrojejunostomy_dependence", "history"),
            ("Gastrostomy status, removed", "gastrostomy_dependence", "history"),
            ("Planned gastrostomy placement", "gastrostomy_dependence", "risk"),
            ("Gastrostomy dependence after takedown", "gastrostomy_dependence", "history"),
        )
        for text, key, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(states(text, key), {expected})
        for text in ("Gastrostomy", "G-tube", "GJ", "Gastrotomy"):
            with self.subTest(text=text):
                self.assertFalse(positive_ids(text))

    def test_pn_dependence_and_explicit_chronic_status_do_not_mean_temporary_pn(self):
        key = "parenteral_nutrition_dependence"
        for text in ("TPN dependence", "Dependent on parenteral nutrition", "Dependence on home parenteral nutrition",
                     "Long term current use of total parenteral nutrition"):
            with self.subTest(text=text):
                self.assertEqual(states(text, key), {"positive"})
        for text in ("On TPN", "Short term PN", "TPN started today", "Planning long term parenteral nutrition",
                     "No longer TPN dependent", "TPN dependence resolved"):
            with self.subTest(text=text):
                self.assertNotIn(key, positive_ids(text))

    def test_completed_transplants_and_explicit_status(self):
        kidney = "kidney_transplant_status"
        for text in ("Renal transplant recipient", "s/p kidney transplant", "Kidney transplant in 2020",
                     "Transplanted kidney", "Living donor kidney transplant status", "Kidney transplant status, evaluation for fever"):
            with self.subTest(text=text):
                self.assertEqual(states(text, kidney), {"positive"})
        stem = "hematopoietic_stem_cell_transplant_status"
        for text in ("s/p BMT", "HSCT status", "Bone marrow transplant recipient", "Stem cells transplant status (CMS/HCC)",
                     "Stem cell transplant status", "s/p allogeneic stem cell transplantation", "Autologous stem cell transplantation in 2020"):
            with self.subTest(text=text):
                self.assertEqual(states(text, stem), {"positive"})

    def test_transplant_candidates_donors_and_nonhematopoietic_cell_therapy_do_not_match_status(self):
        for text in ("Kidney transplant candidate", "Awaiting HSCT", "Renal transplant planned", "HSCT donor",
                     "Donor for bone marrow transplant", "Evaluation for kidney transplant", "Scheduled BMT",
                     "Mesenchymal stem cell transplant status", "Stromal stem cell transplant status",
                     "Nonhematopoietic stem cell transplant status"):
            with self.subTest(text=text):
                self.assertFalse(positive_ids(text))
        self.assertEqual(states("Kidney transplant", "kidney_transplant_status"), {"uncertain"})

    def test_fontan_requires_documented_completed_circulation(self):
        key = "fontan_physiology"
        for text in ("s/p Fontan", "Fontan physiology", "Fontan circulation"):
            self.assertEqual(states(text, key), {"positive"})
        for text in ("Fontan candidate", "Fontan planned", "Hemi-Fontan", "Single ventricle physiology"):
            with self.subTest(text=text):
                self.assertNotIn(key, positive_ids(text))


class ChronicSourceTests(unittest.TestCase):
    def test_only_diagnosis_fields_and_configured_destination_are_scanned(self):
        sheet = {"fields": {"Diagnoses": "Asthma", "Other": "Cystic fibrosis", "Respiratory": "CHARGE syndrome"}}
        self.assertEqual({r["id"] for r in chronic_diagnosis_records(sheet)}, {"asthma"})
        result = chronic_diagnosis_records(sheet, {"diagnoses_destination": "Other"})
        self.assertEqual({r["id"] for r in result}, {"asthma", "cystic_fibrosis"})

    def test_failed_diagnosis_import_blocks_retained_text(self):
        self.assertEqual(records("Asthma", import_warnings={"a": []}), [])
        self.assertEqual(records("Asthma", import_warnings=None), [])
        self.assertEqual(positive_ids("Asthma"), {"asthma"})

    def test_equipment_medications_labs_and_other_sources_do_not_infer_diagnoses(self):
        sheet = {"fields": {"Diagnoses": ""}, "medications": [{"name": "insulin"}],
                 "labs": {"rows": [{"component": "glucose", "value": "high"}]},
                 "devices": {"rows": [{"kind": "G-tube"}]}, "ventilation": {"mode": "known"}}
        self.assertEqual(chronic_diagnosis_records(sheet), [])

    def test_duplicate_aliases_and_repeated_lines_produce_one_record_per_state(self):
        result = records("Cystic fibrosis (CF)\nCystic fibrosis (CF)")
        self.assertEqual(result, [{"id": "cystic_fibrosis", "state": "positive", "line": "Cystic fibrosis (CF)"}])

    def test_sources_and_catalog_are_not_mutated(self):
        sheet = {"fields": {"Diagnoses": "1. Asthma\n2. CKD stage 3"}, "import_warnings": {}}
        before = deepcopy(sheet)
        catalog_before = deepcopy(CHRONIC_PHRASE_CATALOG)
        self.assertEqual({r["id"] for r in chronic_diagnosis_records(sheet)}, {"asthma", "chronic_kidney_disease"})
        self.assertEqual(sheet, before)
        self.assertEqual(CHRONIC_PHRASE_CATALOG, catalog_before)
        self.assertEqual(chronic_diagnosis_records(None), [])
        self.assertEqual(chronic_diagnosis_records({"fields": None}), [])


if __name__ == "__main__":
    unittest.main()
