"""Synthetic medication orders through import, display, and print."""
from copy import deepcopy
from html import unescape
import re

import fitz
import pytest

from categories import (apply_category_rules, catalog, default_categories, placement,
                        set_category_rule, target_snapshot)
from exports import handoff_html, handoff_pdf, handoff_text
from fen_gi import effective_section
from importing import import_sections
from medications import parse_medications, visible
from models import fields_with_medications, new_sheet, new_vault, validate_vault
from note_generator import get_phrase_catalog
from note_medication_rules import medication_note_candidates
from note_medications import build_note_medications
from problem_review import suggestions


def order(name, route="Oral"):
    result = parse_medications(f"{name}\t1 mg\t{route}\tDaily")
    assert not result.error
    return result.rows[0]


def test_all_five_orders_import_and_print_under_their_own_headings_once():
    block = (
        "bbbbbbbbbbbb\nMedications:\n"
        "• remdesivir (VEKLURY) IVPB\t50 mg\tIntravenous\tDaily\n"
        "• vitamin A capsule\t10,000 Units\tOral\tOnce\n"
        "• levalbuterol (XOPENEX) solution\t0.63 mg\tNebulization\tq4h PRN\n"
        "• spironolactone (ALDACTONE) tablet\t5 mg\tOral\tDaily\n"
        "• cetirizine (ZYRTEC) solution\t5 mg\tOral\tDaily\n"
        "BBBBBBBBBBBB\n"
    )
    result = import_sections(new_sheet("P4101"), block, new_vault()["settings"])
    assert not result.errors and len(result.sheet["medications"]) == 5
    sheet = result.sheet
    before = deepcopy(sheet)
    fields = fields_with_medications(sheet)
    assert "Antivirals\n" in fields["Infectious Disease"]
    for name in ("remdesivir", "vitamin A"):
        assert name in fields["Infectious Disease"].split("Antivirals\n")[1]
    assert "Bronchodilators\nlevalbuterol" in fields["Respiratory"]
    assert "Antihistamine\ncetirizine" in fields["Respiratory"]
    assert "Diuretics\nspironolactone" in fields["Cardiovascular"]
    assert "spironolactone" not in fields["FEN / GI"]
    assert "Diuretics" not in fields["FEN / GI"]
    assert not fields["Other Medications"]
    assert "0.63 mg | Nebulization | Q4H PRN" in fields["Respiratory"]
    assert "10,000 Units | Oral | Once" in fields["Infectious Disease"]

    web = unescape(re.sub(r"<[^>]+>", " ", handoff_html(sheet)))
    with fitz.open(stream=handoff_pdf(sheet), filetype="pdf") as pdf:
        printed = " ".join(page.get_text() for page in pdf)
    for output in (handoff_text(sheet), web, printed):
        output = " ".join(output.split())
        for term in ("remdesivir", "vitamin A", "levalbuterol", "spironolactone", "cetirizine",
                     "Antivirals", "Antihistamine", "Bronchodilators", "Diuretics spironolactone"):
            assert output.count(term) == 1
    assert sheet == before


@pytest.mark.parametrize("name, route, group", [
    ("[START ON 01/02/2027] REMDESIVIR in sodium chloride 0.9%", "Intravenous", "antiviral"),
    ("Veklury", "IV", "antiviral"),
    ("vitamin A palmitate capsule", "Oral", "antiviral"),
    ("AQUASOL A injection", "Intramuscular", "antiviral"),
    ("retinyl palmitate", "Oral", "antiviral"),
    ("[Held by provider] vitamin A", "NG Tube", "antiviral"),
    ("levalbuterol HCl nebulizer solution", "Nebulization", "bronchodilator"),
    ("XOPENEX HFA inhaler", "Inhalation", "bronchodilator"),
    ("spironolactone suspension", "G Tube", "cv_diuretic"),
    ("Aldactone", "Oral", "cv_diuretic"),
    ("Carospir", "Oral", "cv_diuretic"),
    ("cetirizine HCl syrup", "Oral", "antihistamine"),
    ("cetirzine tablet", "Oral", "antihistamine"),
    ("Zyrtec", "Oral", "antihistamine"),
    ("Quzyttir", "Intravenous", "antihistamine"),
])
def test_saved_automatic_orders_support_epic_names_and_known_prefixes(name, route, group):
    row = order(name, route)
    path = placement(row)
    assert path["id"] == "group:" + group
    assert path["section"] == effective_section(row)


@pytest.mark.parametrize("name, route", [
    ("vitamin A & D ointment", "Topical"),
    ("vitamin A and D", "Oral"),
    ("vitamin A, C, D, E", "Oral"),
    ("vitamin A-D ointment", "Topical"),
    ("vitamin A cream", "Topical"),
    ("multivitamin with vitamin A", "Oral"),
    ("vitamin A", "Topical"),
    ("vitamin ACADEMY", "Oral"),
    ("levalbuterolX", "Nebulization"),
    ("levocetirizine", "Oral"),
    ("cetirizine-pseudoephedrine", "Oral"),
    ("spironolactone-hydrochlorothiazide", "Oral"),
    ("spironolactoneX", "Oral"),
    ("remdesivirX", "IV"),
])
def test_similar_names_and_combination_products_are_not_rerouted(name, route):
    assert placement(order(name, route))["id"] not in {
        "group:antiviral", "group:bronchodilator", "group:cv_diuretic", "group:antihistamine"
    }


def test_cardiac_and_fen_gi_diuretics_stay_separate():
    sheet = new_sheet("P4101")
    sheet["medications"] = [order("spironolactone"), order("furosemide")]
    fields = fields_with_medications(sheet)
    assert "Diuretics\nspironolactone" in fields["Cardiovascular"]
    assert "furosemide" not in fields["Cardiovascular"]
    assert "Diuretics\nfurosemide" in fields["FEN / GI"]
    assert "spironolactone" not in fields["FEN / GI"]


@pytest.mark.parametrize("name", ["remdesivir", "vitamin A", "levalbuterol",
                                  "spironolactone", "cetirizine"])
def test_explicit_mapping_and_visibility_take_precedence(name):
    row = order(name)
    settings = set_category_rule({}, name, "system:Other Medications", "exact", "Oral", "Daily")
    moved, = apply_category_rules([row], settings)
    assert placement(moved)["id"] == "system:Other Medications"
    assert effective_section(moved) == "Other Medications"
    excluded = [dict(row, hidden=True), dict(row, include=False), dict(row, section="Ignore"),
                order(name + " ADS Override Pull")]
    assert not any(visible(item) for item in apply_category_rules(excluded, {}))
    ignored = dict(row, category_path=target_snapshot("system:Ignore", default_categories()))
    broad = set_category_rule({}, name, "system:Other Medications", "prefix")
    assert not visible(apply_category_rules([ignored], broad)[0])


def test_new_headings_do_not_create_a_diagnosis_or_change_antibiotic_review():
    sheet = new_sheet("P4101")
    sheet["medications"] = [order("remdesivir", "Intravenous"), order("vitamin A"),
                            order("levalbuterol", "Nebulization"), order("spironolactone"),
                            order("cetirizine")]
    assert "sepsis" not in {item["key"] for item in suggestions(sheet)}
    meds = build_note_medications(sheet)
    assert {m["source_name"]: m["section"] for m in meds["entries"]} == {
        "remdesivir": "Infectious Disease", "vitamin A": "Infectious Disease",
        "levalbuterol": "Respiratory", "spironolactone": "Cardiovascular",
        "cetirizine": "Respiratory",
    }
    assert not medication_note_candidates(meds, support={}, catalog=get_phrase_catalog())
    sheet["medications"].append(order("cefepime", "Intravenous"))
    evidence = next(item["evidence"] for item in suggestions(sheet) if item["key"] == "sepsis")
    assert "cefepime" in evidence and "vitamin A" not in evidence and "remdesivir" not in evidence


def test_old_catalog_remains_valid_and_preserves_existing_custom_categories():
    vault = new_vault()
    added = {"group:bronchodilator", "group:antihistamine", "group:cv_diuretic"}
    vault["settings"]["medication_categories"] = [
        dict(item, id="custom:" + item["id"]) if item["id"] in added else item
        for item in default_categories()
    ]
    before = deepcopy(vault)
    validate_vault(vault)
    labels = {item["id"]: item["name"] for item in catalog(vault["settings"])}
    for key in added:
        assert labels[key] == labels["custom:" + key] + " (default)"
    assert vault == before
