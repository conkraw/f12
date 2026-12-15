"""Synthetic B-block checks for medication placement and independent prompts."""
from copy import deepcopy
from html import unescape
from io import BytesIO
import re
import unittest

from pypdf import PdfReader

from categories import (apply_category_rules, catalog, default_categories, placement,
                        save_category, set_category_rule, target_snapshot)
from electrolyte_evidence import electrolyte_supported_ids
from exports import handoff_html, handoff_pdf, handoff_text
from fen_gi import effective_section
from importing import import_replacement
from medications import parse_medications, visible
from models import fields_with_medications, new_vault, validate_vault
from problem_review import suggestions


def line(name, dose="1 mg", route="Intravenous", frequency="q12h", rate="", admin=""):
    return "\t".join(("•", name, dose, route, frequency, "", rate, admin))


def imported(*lines, settings=None):
    body = "\n".join(("b" * 12, "Medications:", *lines, "b" * 12))
    result = import_replacement("P4102", body, settings or new_vault()["settings"])
    if result.errors:
        raise AssertionError(result.errors)
    return result.sheet


DRIP = line("vecuronium (Norcuron) 25 mg 25 mL infusion", "0.07 mg/kg/hr (Dosing Weight)",
            "Intravenous", "Continuous", "1 mL/hr at 11/20/26 0901", "0.09 mg/kg/hr at 11/20/26 0901")
BOLUS = line("vecuronium (Norcuron) injection 2 mg", "2 mg", "Intravenous", "q1h PRN")
ORDERS = (
    line("alprostadil (Prostin VR) 250 mcg in D5W 25 mL syringe", "0.01 mcg/kg/min",
         "Intravenous", "Continuous", "1 mL/hr at 11/20/26 0901", "0.03 mcg/kg/min at 11/20/26 0901"),
    line("peramivir (PF) (Rapivab) injection 150 mg", "150 mg", "Intravenous", "q24h"),
    line("oseltamivir (Tamiflu) capsule 30 mg", "30 mg", "Oral", "q12h"),
    line("cholecalciferol (Vitamin D3) solution 10 mcg", "10 mcg", "Per J Tube", "Daily"),
    line("potassium chloride solution 6 mEq", "6 mEq", "Per J Tube", "q8h"), DRIP, BOLUS,
)


class HandoffMedicationGroups(unittest.TestCase):
    def test_source_orders_print_once_with_current_rates_in_all_outputs(self):
        sheet = imported(*ORDERS)
        before = deepcopy(sheet)
        fields = fields_with_medications(sheet)
        for section, heading, name in (
            ("Cardiovascular", "Prostaglandin Therapy", "alprostadil"),
            ("Infectious Disease", "Antivirals", "peramivir"),
            ("FEN / GI", "Vitamin D Supplementation", "cholecalciferol"),
            ("FEN / GI", "Hypokalemia", "potassium chloride"),
            ("Neurologic", "Paralytic Infusions", "vecuronium (Norcuron)"),
            ("Neurologic", "Paralytic PRN", "vecuronium 2 mg"),
        ):
            self.assertIn(heading + "\n" + name, fields[section])
        self.assertIn("oseltamivir", fields["Infectious Disease"])
        html = re.sub(r"<(style|script).*?</\1>", "", handoff_html(sheet), flags=re.S)
        pdf = " ".join(page.extract_text() for page in PdfReader(BytesIO(handoff_pdf(sheet))).pages)
        for text in (handoff_text(sheet), unescape(re.sub("<[^>]*>", " ", html)), pdf):
            text = " ".join(text.split())
            for marker in ("alprostadil", "peramivir", "oseltamivir", "cholecalciferol",
                           "potassium chloride", "Antivirals", "Prostaglandin Therapy", "Hypokalemia",
                           "Vitamin D Supplementation", "Paralytic Infusions", "Paralytic PRN",
                           "0.09 mg/kg/hr", "0.03 mcg/kg/min"):
                self.assertEqual(text.count(marker), 1, marker)
            self.assertEqual(text.count("vecuronium"), 2)
            self.assertNotIn("0.07 mg/kg/hr", text)
            self.assertNotIn("0.01 mcg/kg/min", text)
        self.assertEqual(sheet, before)

    def test_alternate_spellings_and_intermittent_replacement(self):
        for name, route, expected in (
            ("Prostin VR syringe", "IV", "group:prostaglandin"),
            ("[Held by provider] Rapivab", "Intravenous", "group:antiviral"),
            ("Tamiflu", "Oral", "group:antiviral"),
            ("Vitamin D3", "Per NG Tube", "gi:vitamin_d"),
            ("KCl", "PO", "gi:hypokalemia"),
            ("Klor-Con extended release tablet", "Oral", "gi:hypokalemia"),
            ("Potassium Chloride 10 mEq in 100 mL IVPB", "Intravenous", "gi:hypokalemia"),
        ):
            with self.subTest(name=name):
                row = parse_medications(line(name, "10 mEq", route)).rows[0]
                self.assertEqual(placement(row)["id"], expected)
                self.assertEqual(placement(row)["section"], effective_section(row))

    def test_kcl_maintenance_fluids_and_other_ingredients_do_not_move(self):
        for name, route, frequency in (
            ("Potassium chloride 20 mEq in sodium chloride 0.9 % 1,000 mL infusion", "IV", "Continuous"),
            ("D5NS with KCl 20 mEq", "IV", "Continuous"),
            ("Pediatric PN with potassium chloride", "IV", "Continuous"),
            ("potassium chloride in dextrose 5 % infusion", "IV", "Continuous"),
            ("potassium phosphate solution", "Per J Tube", "q6h"),
            ("potassium iodide", "Oral", "Daily"),
            ("potassium chloride / sodium chloride", "Oral", "Daily"),
            ("cholecalciferol with calcium", "Oral", "Daily"),
            ("calcium carbonate-vitamin D3", "Oral", "Daily"),
            ("potassium chloride flush", "IV", "Once"),
        ):
            with self.subTest(name=name):
                row = parse_medications(line(name, "10 mEq", route, frequency)).rows[0]
                self.assertNotIn(placement(row)["id"], ("gi:vitamin_d", "gi:hypokalemia"))
        fluid = imported(line("KCl 20 mEq in D5NS 500 mL infusion", "20 mL/hr", "IV", "Continuous"))
        self.assertEqual(placement(fluid["medications"][0])["id"], "gi:iv_fluids")
        self.assertNotIn("hypokalemia", electrolyte_supported_ids(fluid))

    def test_broad_vecuronium_rule_does_not_merge_drip_and_prn(self):
        for target in ("group:paralytic_prn", "group:paralytic_infusion", "infusion:Neurologic"):
            settings = set_category_rule(new_vault()["settings"], "vecuronium", target)
            rows = imported(DRIP, BOLUS, settings=settings)["medications"]
            self.assertEqual([placement(row)["id"] for row in rows],
                             ["group:paralytic_infusion", "group:paralytic_prn"])
        settings = set_category_rule(settings, "vecuronium", "system:Ignore")
        self.assertFalse(any(visible(r) for r in imported(DRIP, BOLUS, settings=settings)["medications"]))

    def test_custom_tamiflu_category_and_specific_order_overrides(self):
        settings = save_category(new_vault()["settings"], "Influenza antivirals", "Infectious Disease",
                                 ident="custom:flu", parent="group:antiviral")
        settings = set_category_rule(settings, "oseltamivir", "custom:flu")
        rows = imported(ORDERS[1], ORDERS[2], settings=settings)["medications"]
        self.assertEqual([placement(row)["id"] for row in rows], ["custom:flu", "custom:flu"])
        settings = set_category_rule(settings, rows[0]["name"], "group:antiviral", "exact", "Intravenous", "q24h")
        self.assertEqual(placement(apply_category_rules(rows, settings)[0])["id"], "group:antiviral")
        settings = set_category_rule(settings, "oseltamivir", "system:Ignore")
        self.assertEqual(placement(imported(line("Rapivab"), settings=settings)["medications"][0])["id"],
                         "group:antiviral")

    def test_existing_catalog_handles_new_names_and_keeps_original_settings(self):
        vault = new_vault()
        added = {"group:prostaglandin", "gi:hypokalemia", "gi:vitamin_d"}
        vault["settings"]["medication_categories"] = [
            dict(item, id="custom:" + item["id"]) if item["id"] in added else item
            for item in default_categories()
        ]
        before = deepcopy(vault)
        validate_vault(vault)
        items = {item["id"]: item["name"] for item in catalog(vault["settings"])}
        for key in added:
            self.assertEqual(items[key], items["custom:" + key] + " (default)")
        self.assertEqual(vault, before)

    def test_display_labels_do_not_add_problems_or_prompts(self):
        sheet = imported(*ORDERS)
        self.assertNotIn("sepsis", {p["key"] for p in suggestions(sheet)})
        self.assertNotIn("K", {p["key"] for p in suggestions(sheet)})
        self.assertNotIn("hypokalemia", electrolyte_supported_ids(imported(line("KCl", "5 mEq", "Oral"))))
        self.assertIn("hypokalemia", electrolyte_supported_ids(sheet))
        with_antibiotic = imported(line("Tamiflu", "30 mg", "PO"), line("Rapivab"), line("cefepime"))
        evidence = next(p["evidence"] for p in suggestions(with_antibiotic) if p["key"] == "sepsis")
        self.assertIn("cefepime", evidence)
        self.assertNotIn("Tamiflu", evidence)
        self.assertNotIn("Rapivab", evidence)

    def test_ignore_hidden_excluded_and_exact_overrides_remain_effective(self):
        rows = imported(*ORDERS)["medications"]
        for row in rows:
            for field, value in (("include", False), ("hidden", True)):
                self.assertFalse(visible(apply_category_rules([dict(row, **{field: value})], {})[0]))
            ignored = dict(row, category_path=target_snapshot("system:Ignore", default_categories()))
            self.assertFalse(visible(apply_category_rules([ignored], {})[0]))
            for target in ("system:Ignore", "system:Other Medications"):
                settings = set_category_rule({}, row["name"], target, "exact", row["route"], row["frequency"])
                self.assertEqual(placement(apply_category_rules([ignored], settings)[0])["id"], target)
