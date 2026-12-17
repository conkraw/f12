"""Synthetic imports, mixed patient lists and cached face pages for 6.159."""
from copy import deepcopy

import fitz
import pytest

from categories import placement
from face_page_utility import PREVIEW_KEY, create_face_page, preview_matches
from import_review import diagnostic
from importing import import_replacement
from models import new_sheet, new_vault, validate_sheet
from pdf_cache import SessionPdfCache, cached_handoffs_pdf
from safety_cover import COVER_COLUMNS, safety_cover_rows
from safety_cover_render import _COL_WIDTHS, _WIDTH, _MARGIN, safety_cover_pdf
from test_safety_cover_print import NOW, html_cover_records, patient, typical_census


def imported(drug="pantoprazole (Protonix) 10 mg", room="P4401"):
    row = "\t".join(("•", drug, "10 mg", "Oral", "Daily", "", "", ""))
    source = "\n".join((
        "bbbbbbbb", "Medications:", row, "bbbbbbbb",
        "iiiiiiii", "NUTRITION:", "Wt Readings from Last 1 Encounters:",
        "01/02/26\t10.3 kg (53%, Z= 0.07)*", "Dosing Weight:", "9.50 kg", "iiiiiiii",
        "ahahahah", "Active IP Orders", "Lab", "\tCBC and differential",
        "\t\tFrequency: Daily", "\t\tNumber of Occurrences: Until Specified", "ahahahah",
    ))
    result = import_replacement(room, source, new_vault()["settings"])
    assert not result.errors and result.sheet is not None
    return result.sheet


def cells(sheet):
    row = safety_cover_rows([sheet], NOW)[0]
    return row["dosing_weight"], row["ppi"], row["labs"]


def test_real_import_preserves_dosing_weight_and_no_measured_fallback():
    sheet = imported()
    before = deepcopy(sheet)
    assert placement(sheet["medications"][0])["id"] == "gi:prophylaxis"
    assert sheet["nutrition"]["weight"] == "10.3 kg"
    assert cells(sheet) == ("9.50 kg", "Yes", "Yes")
    assert sheet == before
    sheet["dosing_weight"] = ""
    assert cells(sheet)[0] == "-"
    sheet["dosing_weight"] = "2550 g"
    assert cells(sheet)[0] == "2550 g"
    assert cells(new_sheet("P4403")) == ("-", "No", "No")


@pytest.mark.parametrize("drug", [
    "omeprazole-sodium bicarbonate", "pantoprazole", "lansoprazole",
    "dexlansoprazole", "rabeprazole", "esomeprazole", "Prilosec", "Protonix",
    "Prevacid", "Dexilant", "AcipHex", "Nexium", "Zegerid",
])
def test_generic_and_brand_ppis(drug):
    assert cells(imported(drug))[1] == "Yes"


@pytest.mark.parametrize("drug", [
    "famotidine (Pepcid)", "[Held by provider] pantoprazole", "[DISCONTINUED] omeprazole",
    "[START ON 01/01/2030] lansoprazole", "[Paused] Protonix", "omeprazoleX",
    "pantoprazole (on hold)",
])
def test_only_active_ppis_count(drug):
    sheet = imported(drug)
    if drug.startswith("famotidine"):
        assert placement(sheet["medications"][0])["id"] == "gi:prophylaxis"
    assert cells(sheet)[1] == "No"


@pytest.mark.parametrize("change", [{"hidden": True}, {"include": False}, {"last_admin_status": "held"}])
def test_unavailable_medication_does_not_count(change):
    sheet = imported()
    sheet["medications"][0].update(change)
    assert cells(sheet)[1] == "No"


def test_labs_follow_only_current_lab_orders():
    sheet = patient(cxr_frequency="Daily", therapy=("PT",), mrsa="Not Detected", ordered=True)
    assert cells(sheet)[2] == "No"
    row = {"category": "lab", "name": "CBC (On Hold)", "frequency": "Daily",
           "duration": "Until discontinued"}
    sheet["active_orders"]["rows"].append(row)
    assert cells(sheet)[2] == "No"
    row.update(name="CBC", frequency="Once")
    assert cells(sheet)[2] == "Yes"
    sheet.pop("active_orders")
    assert cells(sheet)[2] == "No"


def test_import_failure_cannot_reuse_a_previous_value():
    sheet = imported()
    sheet["import_warnings"] = {
        "b": [diagnostic("b", "section_parse_failed")],
        "i": [diagnostic("i", "section_parse_failed")],
        "ah": [diagnostic("ah", "section_parse_failed", action="active_orders_hidden")],
    }
    validate_sheet(sheet)
    assert cells(sheet) == ("-", "No", "No")


def test_quick_preview_and_cached_packet_keep_each_rooms_values():
    first = imported()
    second = imported("famotidine", "P4403")
    second.update(dosing_weight="", active_orders=None)
    sources = {s["room"]: s for s in (second, first)}
    state = {}
    assert create_face_page(state, sources, authorize=lambda: True, printed_at=NOW)
    preview = state[PREVIEW_KEY]
    records = html_cover_records(preview["html"])
    keys = ("room", "dosing_weight", "ppi", "labs")
    assert [tuple(row[k] for k in keys) for row in records] == [
        ("P4401", "9.50 kg", "Yes", "Yes"), ("P4403", "-", "No", "No")]
    cache = SessionPdfCache()
    for expected in ("Yes", "No"):
        payload = cached_handoffs_pdf([first, second], cache, NOW, include_safety_cover=True)
        with fitz.open(stream=payload, filetype="pdf") as doc:
            words = doc[0].get_text("words")
            for room, flag in (("P4401", expected), ("P4403", "No")):
                y = next(w[1] for w in words if w[4] == room)
                for title in ("PPI", "Labs"):
                    heading = next(w for w in words if w[4] == title)
                    x = (heading[0] + heading[2]) / 2
                    assert [w[4] for w in words if w[0] < x < w[2] and abs(w[1] - y) < 2] == [flag]
        first.update(medications=[], active_orders=None, dosing_weight="12 kg")
        assert not preview_matches(preview, sources)


@pytest.mark.parametrize("size", [25, 30, 35])
def test_populated_fifteen_column_face_page_fits(size):
    assert len(_COL_WIDTHS) == len(COVER_COLUMNS) == 15
    assert sum(_COL_WIDTHS) == _WIDTH - 2 * _MARGIN
    sample = imported()
    group = typical_census(size)
    for i, sheet in enumerate(group):
        sheet["dosing_weight"] = ("3.125 kg", "22 kg", "115.5 kg", "")[i % 4]
        if i % 2:
            sheet["medications"] = deepcopy(sample["medications"])
        if i % 3:
            sheet["active_orders"]["rows"].extend(deepcopy(sample["active_orders"]["rows"]))
    with fitz.open(stream=safety_cover_pdf(group, NOW), filetype="pdf") as doc:
        assert len(doc) == 1
        assert all(s["room"] in doc[0].get_text() for s in group)
        assert doc[0].rect.width == 792 and doc[0].rect.height == 612
