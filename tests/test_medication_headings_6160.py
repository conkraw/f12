"""Synthetic regression tests for the two new handoff display groups."""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from categories import (apply_category_rules, catalog, default_categories, placement,
                        set_category_rule, validate_settings)
from exports import handoff_html, handoff_pdf, handoff_text
from fen_gi import effective_section
from importing import import_sections
from medications import parse_medications, validate_medication, visible
from models import fields_with_medications, new_sheet, new_vault
from note_generator import get_phrase_catalog
from note_medication_rules import medication_note_candidates
from note_medications import build_note_medications


def order(name, frequency="Once"):
    result = parse_medications(f"{name}\t1 mg\tIntravenous\t{frequency}")
    assert not result.error
    return result.rows[0]


def test_one_time_and_daily_import_print_once_in_their_groups():
    block = (
        "bbbbbbbbbbbb\nMedications:\n"
        "• magnesium sulfate in water 1 g/25 mL IVPB\t1 g\tIntravenous\tOnce\n"
        "• phytonadione (VITAMIN K1) injection\t1 mg\tIntravenous\tDaily\n"
        "BBBBBBBBBBBB\n"
    )
    result = import_sections(new_sheet("P4101"), block, new_vault()["settings"])
    assert not result.errors
    sheet = result.sheet
    original = deepcopy(sheet)
    fields = fields_with_medications(sheet)
    assert "Hypomagnesemia\nmagnesium sulfate" in fields["FEN / GI"]
    assert "1 g | IV | Once" in fields["FEN / GI"]
    assert "Coagulopathy\nphytonadione" in fields["Hematology"]
    assert "1 mg | IV | Daily" in fields["Hematology"]
    assert not fields["Other Medications"]
    pdf = PdfReader(BytesIO(handoff_pdf(sheet)))
    for output in (handoff_text(sheet), handoff_html(sheet), "\n".join(p.extract_text() for p in pdf.pages)):
        for text in ("Hypomagnesemia", "magnesium sulfate", "Coagulopathy", "phytonadione"):
            assert output.count(text) == 1
    meds = build_note_medications(sheet)
    assert [entry["section"] for entry in meds["entries"]] == ["FEN / GI", "Hematology"]
    # A display label alone must not select a new plan. Magnesium sulfate
    # already produces the original name-based prompt for clinician review.
    candidates = medication_note_candidates(meds, support={}, catalog=get_phrase_catalog())
    assert [item["id"] for item in candidates] == ["hypomagnesemia"]
    assert sheet == original


@pytest.mark.parametrize("name, frequency, target", [
    ("Magnesium sulfate 50% injection", "q8h", "gi:hypomagnesemia"),
    ("MAGNESIUM SULPHATE IVPB", "Once", "gi:hypomagnesemia"),
    ("MgSO4 in sodium chloride 0.9%", "Once", "gi:hypomagnesemia"),
    ("phytonadione (AQUA-MEPHYTON)", "Once", "group:coagulopathy"),
    ("Mephyton", "Daily", "group:coagulopathy"),
])
def test_automatic_placement_on_saved_orders(name, frequency, target):
    row = order(name, frequency)
    path = placement(row)
    assert path["id"] == target
    assert path["section"] == effective_section(row)


@pytest.mark.parametrize("name", [
    "magnesium oxide", "magnesium chloride", "magnesium sulfateX",
    "TPN with magnesium sulfate", "multivitamin with phytonadione", "vitamin K2",
])
def test_other_ingredients_and_mixtures_do_not_match(name):
    assert placement(order(name))["id"] not in {"gi:hypomagnesemia", "group:coagulopathy"}


@pytest.mark.parametrize("name", ["magnesium sulfate", "phytonadione"])
def test_saved_placement_and_visibility_still_win(name):
    row = order(name)
    settings = set_category_rule({}, name, "system:Respiratory", "exact", "Intravenous", "Once")
    moved, = apply_category_rules([row], settings)
    assert effective_section(moved) == "Respiratory"
    assert placement(moved)["id"] == "system:Respiratory"
    excluded = [dict(row, hidden=True), dict(row, include=False), dict(row, section="Ignore"),
                order(name + " ADS Override Pull")]
    assert not any(visible(item) for item in apply_category_rules(excluded, {}))


def test_older_catalog_and_saved_choices_are_supported_without_rewriting():
    new_ids = {"gi:hypomagnesemia", "group:coagulopathy"}
    old = {"medication_categories": [c for c in default_categories() if c["id"] not in new_ids]}
    before = deepcopy(old)
    validate_settings(old)
    assert new_ids <= {c["id"] for c in catalog(old)}
    assert old == before
    validate_medication(dict(order("magnesium sulfate"), gi_mode="hypomagnesemia"))
    validate_medication(dict(order("phytonadione"), group_mode="coagulopathy"))
