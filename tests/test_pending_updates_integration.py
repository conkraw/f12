"""Synthetic end-to-end checks for the v6.121 handoff and note update."""
from copy import deepcopy
from datetime import datetime
from html import unescape
from io import BytesIO
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import fitz
import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_sections
from lab_windows import display_clock
from medications import parse_medications
from models import new_sheet, new_vault
from note_generator import generate_note
from note_word import render_note_docx
from problem_review import suggestions


NOW = datetime(2026, 11, 30, 12, tzinfo=ZoneInfo("America/New_York"))
STAMP = "11/30/2026 08:00"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def block(letter, body):
    return letter * 16 + "\n" + body + "\n" + letter * 16


def imported(diagnoses="", labs=(), capd=None):
    parts = []
    if diagnoses:
        parts.append(block("a", "Diagnoses:\n" + diagnoses))
    if labs:
        parts.append(block("g", "LABS:\nComponent\tValue\tDate\n" + "\n".join(
            "\t".join(row) for row in labs)))
    if capd is not None:
        parts.append(block("y", "CAPD: " + str(capd)))
    result = import_sections(new_sheet("P4102"), "\n".join(parts), new_vault()["settings"])
    assert not result.errors, result.errors
    return result.sheet


def medication(name, dose, route, frequency="BID"):
    parsed = parse_medications("Medications:\n" + "\t".join((name, dose, route, frequency)))
    assert not parsed.error, parsed.error
    assert len(parsed.rows) == 1
    return parsed.rows[0]


def outputs(sheet):
    """Exercise each actual handoff export, not isolated formatting helpers."""
    with display_clock(NOW):
        text = handoff_text(sheet, printed_at=NOW)
        html = handoff_html(sheet, printed_at=NOW)
        payload = handoff_pdf(sheet, printed_at=NOW)
    pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(payload)).pages)
    html_text = unescape(re.sub(r"<[^>]+>", " ", re.sub(
        r"<style.*?</style>|<script.*?</script>", "", html, flags=re.S | re.I)))
    return text, html_text, pdf_text, html, payload


def note_outputs(sheet, **kwargs):
    with display_clock(NOW):
        note = generate_note(sheet, **kwargs)
        payload = render_note_docx(note)
    with ZipFile(BytesIO(payload)) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    word_text = "\n".join("".join(n.text or "" for n in p.iter(W + "t"))
                          for p in root.iter(W + "p"))
    return note, word_text, root


def tox_labs(ethanol="46 mg/dL", osmolality_stamp=STAMP):
    return [
        ("NA", "140 mmol/L", STAMP), ("CL", "104 mmol/L", STAMP),
        ("CO2", "18 mmol/L (L)", STAMP), ("GLUCOSE", "90 mg/dL", STAMP),
        ("BUN", "14 mg/dL", STAMP), ("CREATININE", "0.4 mg/dL", STAMP),
        ("SERUM OSMOLALITY", "310 mOsm/kg", osmolality_stamp),
        ("APAP", "<5 ug/mL", STAMP), ("SALICYLATE", "<2 mg/dL", STAMP),
        ("ETOH", ethanol, STAMP),
    ]


def compact(text):
    return re.sub(r"\s+", " ", text)


def test_intubated_capd_zero_and_heparin_flush_keep_independent_meaning_in_all_outputs():
    sheet = imported("Hypokalemia", [("K", "4.1 mmol/L", STAMP)], capd=0)
    sheet["ventilation"] = {"mode": "PRVC", "values": {}}
    sheet["medications"] = [medication("heparin flush injection", "10 Units", "Intracatheter")]
    before = deepcopy(sheet)
    text, html_text, pdf_text, _, _ = outputs(sheet)
    for rendered in (text, html_text, pdf_text):
        assert "Neurobehavioral Monitoring" in compact(rendered)
        assert "CAPD: 0" in compact(rendered)
        assert compact(rendered).count("CAPD: 0") == 1
        assert "heparin" in rendered.lower()
    note, word_text, _ = note_outputs(sheet)
    assert note["neuro_variant"] == "intubated"
    for rendered in (note["text"], word_text):
        assert "NEUROBEHAVIORAL MONITORING" in rendered.upper()
        assert "@ACKZATRISKFORCENTRALVENOUSCATHETEROCCLUSION@" not in rendered
        assert "@ACKZHYPOKALEMIA@" not in rendered
        assert "heparin" in rendered.lower()
    assert sheet == before


def test_complete_overdose_import_calculates_matching_gaps_and_populates_both_note_formats():
    sheet = imported("Drug overdose", tox_labs())
    before = deepcopy(sheet)
    text, html_text, pdf_text, _, payload = outputs(sheet)
    for rendered in (text, html_text, pdf_text):
        rendered = compact(rendered)
        assert re.search(r"Anion gap\s*:?\s*18\b", rendered, re.I)
        assert "Toxicology" in rendered
        assert re.search(r"Osmolal gap\s*:?\s*10\b", rendered, re.I)
        for label in ("Serum osmolality", "Acetaminophen", "Salicylate", "EtOH"):
            assert label in rendered
        assert "<5" in rendered and "<2" in rendered
    note, word_text, _ = note_outputs(sheet)
    for rendered in (note["text"], word_text):
        assert rendered.count("@ACKZTOXIDROME@") == 1
        assert rendered.count("@ACKZMETABOLICACIDOSIS@") == 1
        assert "ACKZACUTEPOISONING" not in rendered
        assert "ACKZMETABOLICACIDOSISSHOCK" not in rendered
        assert "ACKZMETABOLICACIDOSISRESPIRATORYDISTRESS" not in rendered
    assert not any("documented cause" in warning.lower() for warning in note.get("warnings", []))
    with fitz.open(stream=payload, filetype="pdf") as document:
        assert len(document) == 1
        for page in document:
            assert all(page.rect.contains(fitz.Rect(word[:4])) for word in page.get_text("words"))
    assert sheet == before


def test_handoff_electrolyte_diagnosis_requires_lab_or_replacement_without_editing_source():
    sheet = imported("Acute hypokalemia (E87.6)\nBronchiolitis", [("K", "4.1 mmol/L", STAMP)])
    before = deepcopy(sheet)
    for rendered in outputs(sheet)[:3]:
        assert "hypokalemia" not in rendered.lower()
        assert "Bronchiolitis" in rendered
    assert sheet == before
    sheet["medications"] = [medication("potassium chloride", "20 mEq", "Oral")]
    before = deepcopy(sheet)
    for rendered in outputs(sheet)[:3]:
        assert "hypokalemia" in rendered.lower()
    note, word_text, _ = note_outputs(sheet)
    assert "@ACKZHYPOKALEMIA@" in note["text"]
    assert "@ACKZHYPOKALEMIA@" in word_text
    assert sheet == before


def test_censored_ethanol_preserves_detection_limit_and_cannot_be_exact_numeric_gap():
    sheet = imported("Toxidrome", tox_labs(ethanol="<10 mg/dL"))
    text, html_text, pdf_text, _, _ = outputs(sheet)
    for rendered in (text, html_text, pdf_text):
        rendered = compact(rendered)
        assert "<10" in rendered
        assert "Osmolal gap" in rendered
        assert not re.search(r"Osmolal gap\s*:?\s*20(?:\.0)?\s*(?:mOsm|$)", rendered, re.I)


def test_epic_toxicology_component_names_import_and_trend_in_all_handoff_formats():
    earlier = "11/30/2026 06:00"
    current = [row for row in tox_labs()
               if row[0] not in {"SERUM OSMOLALITY", "APAP", "SALICYLATE"}]
    current += [
        ("OSMOLALITY", "310 mOsm/kg", STAMP),
        ("ASA", "20 mg/dL", STAMP),
        ("ACTMNPHEN", "48 ug/mL", STAMP),
        ("OSMOLALITY", "320 mOsm/kg", earlier),
        ("ASA", "35 mg/dL", earlier),
        ("ACTMNPHEN", "120 ug/mL", earlier),
    ]
    sheet = imported("Drug poisoning", current)
    before = deepcopy(sheet)
    for rendered in outputs(sheet)[:3]:
        rendered = compact(rendered)
        for label, older, newer, units in (
                ("Serum osmolality", "320", "310", "mOsm/kg"),
                ("Salicylate", "35", "20", "mg/dL"),
                ("Acetaminophen", "120", "48", "ug/mL")):
            assert re.search(re.escape(label) + r"\s*:\s*" + older + r"\s*" + re.escape(units)
                             + r"\s*(?:->|→)\s*" + newer + r"\s*" + re.escape(units), rendered)
        assert re.search(r"Osmolal gap\s*:\s*10\b", rendered)
    assert sheet == before


def test_mismatched_osmolality_sample_does_not_generate_a_false_paired_gap():
    sheet = imported("Drug overdose", tox_labs(osmolality_stamp="11/30/2026 09:00"))
    for rendered in outputs(sheet)[:3]:
        assert "Serum osmolality" in rendered
        assert not re.search(r"Osmolal gap\s*:?\s*10\b", compact(rendered), re.I)


def test_nattoxicology_are_not_inferred_from_negated_diagnoses():
    sheet = imported("No overdose\nNonaccidental trauma ruled out", tox_labs())
    for rendered in outputs(sheet)[:3]:
        assert "Toxicology" not in rendered
    note, word_text, _ = note_outputs(sheet)
    for rendered in (note["text"], word_text):
        assert "@ACKZTOXIDROME@" not in rendered
        assert "@ACKZNAT@" not in rendered


def test_current_overdose_is_not_hidden_by_a_separate_historical_episode():
    sheet = imported("History of overdose\nCurrent acetaminophen overdose", tox_labs())
    for rendered in outputs(sheet)[:3]:
        assert "Toxicology" in rendered
    note, word_text, _ = note_outputs(sheet)
    assert "@ACKZTOXIDROME@" in note["text"]
    assert "@ACKZTOXIDROME@" in word_text


def test_suspected_nat_and_epidural_hemorrhage_supply_both_plan_phrases_once():
    sheet = imported("Suspected nonaccidental trauma\nEpidural hematoma")
    note, word_text, _ = note_outputs(sheet)
    for rendered in (note["text"], word_text):
        assert rendered.count("@ACKZNAT@") == 1
        assert rendered.count("@ACKZTBI@") == 1


@pytest.mark.parametrize("route,expected", [("Nebulization", True), ("Intravenous", False), ("Both Eyes", False)])
def test_tobramycin_route_changes_only_appropriate_automatic_phrase(route, expected):
    sheet = new_sheet("P4102")
    sheet["medications"] = [medication("tobramycin", "300 mg", route)]
    note, word_text, _ = note_outputs(sheet)
    for rendered in (note["text"], word_text):
        assert ("@ACKZCHRPSEUDOMONASCOLON@" in rendered) is expected
        if expected:
            assert "@ACKZSEPSIS@" not in rendered
        assert "tobramycin" in rendered.lower()


@pytest.mark.parametrize("route", ["Nebulization", "Inhalation"])
def test_inhaled_tobramycin_is_not_handoff_sepsis_evidence_but_separate_antibiotics_remain(route):
    sheet = new_sheet("P4102")
    inhaled = medication("tobramycin", "300 mg", route)
    inhaled["section"] = "Infectious Disease"
    sheet["medications"] = [inhaled]
    assert "sepsis" not in {row["key"] for row in suggestions(sheet, NOW)}
    cefepime = medication("cefepime", "500 mg", "Intravenous")
    cefepime["section"] = "Infectious Disease"
    sheet["medications"].append(cefepime)
    sepsis = next(row for row in suggestions(sheet, NOW) if row["key"] == "sepsis")
    assert "cefepime" in sepsis["evidence"].lower()
    assert "tobramycin" not in sepsis["evidence"].lower()


@pytest.mark.parametrize("route", ["", "Intravenous"])
def test_tobramycin_without_inhaled_evidence_keeps_existing_id_review_behavior(route):
    sheet = new_sheet("P4102")
    row = medication("tobramycin", "40 mg", route or "Intravenous")
    row["route"] = route
    row["section"] = "Infectious Disease"
    sheet["medications"] = [row]
    assert "sepsis" in {item["key"] for item in suggestions(sheet, NOW)}


def test_absent_mrsa_is_bold_in_real_pdf_and_html_without_changing_pending():
    sheet = new_sheet("P4102")
    text, html_text, pdf_text, markup, payload = outputs(sheet)
    for rendered in (text, html_text, pdf_text):
        assert "MRSA Screen: NOT TESTED" in compact(rendered)
    assert "<b>NOT TESTED</b>" in markup
    with fitz.open(stream=payload, filetype="pdf") as document:
        spans = [span for page in document for block in page.get_text("dict")["blocks"] if "lines" in block
                 for line in block["lines"] for span in line["spans"]
                 if re.search(r"\b(?:NOT|TESTED)\b", span["text"])]
        assert "NOT TESTED" in " ".join(span["text"] for span in spans)
        assert all("Bold" in span["font"] for span in spans)
    pending = imported(labs=[("MRSADNA", "Pending", STAMP)])
    for rendered in outputs(pending)[:3]:
        assert "MRSA Screen: Pending" in compact(rendered)
        assert "NOT TESTED" not in rendered
