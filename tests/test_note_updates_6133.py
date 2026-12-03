"""Clinical source matching and final-note behavior for the v6.133 update."""
from copy import deepcopy
from io import BytesIO
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from models import new_sheet
from note_generator import generate_note
from note_settings import with_critical_care_time
from note_word import render_note_docx


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def handoff(diagnoses=""):
    sheet = new_sheet("P4102")
    sheet["fields"]["Diagnoses"] = diagnoses
    return sheet


def word_paragraphs(result, note_type):
    with ZipFile(BytesIO(render_note_docx(result, note_type=note_type))) as package:
        assert package.testzip() is None
        root = ET.fromstring(package.read("word/document.xml"))
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")]


@pytest.mark.parametrize("diagnosis", [
    "E02", "E03", "E03.0", "E03.1", "E03.2", "E03.3", "E03.4", "E03.5", "E03.8", "E03.9", "E89.0",
    "E030", "E031", "E032", "E033", "E034", "E035", "E038", "E039", "E890",
    "Hypothyroidism [E03.9]", "Congenital hypothyroidism without goiter (E03.1)",
    "History of hypothyroidism", "PMH: E03.9", "Underactive thyroid", "Myxedema coma",
])
def test_documented_hypothyroidism_and_codes_add_the_exact_phrase(diagnosis):
    sheet = handoff(diagnosis)
    before = deepcopy(sheet)
    result = generate_note(sheet, note_type="attestation")
    assert result["selected_plan_tokens"] == ["@ACKZHYPOTHYROIDISM@"]
    assert result["text"].count("@ACKZHYPOTHYROIDISM@") == 1
    assert sheet == before


@pytest.mark.parametrize("diagnosis", [
    "E05.9", "E06.3", "E01.8", "P72.2", "E07.9", "E03.6", "E03.91", "E0390", "E8900", "XE039", "E03.9A",
    "No hypothyroidism", "No E03.9", "Hypothyroidism [E03.9] ruled out", "E03.9 (ruled out)",
    "Resolved hypothyroidism [E03.9]", "Hypothyroidism [E03.9], resolved",
    "Family history of hypothyroidism [E03.9]", "Family history:\nE03.9",
    "Without goiter or hypothyroidism", "No hypothyroidism without goiter (E03.1)",
    "Mother has hypothyroidism", "Screening for hypothyroidism", "Newborn screening: E03.9",
    "Risk for hypothyroidism", "Hyperthyroidism", "Thyroid nodule",
    "Pretibial myxedema", "Localized myxoedema", "Graves disease with pretibial myxedema",
])
def test_other_thyroid_codes_and_nonpatient_or_negative_mentions_do_not_add_phrase(diagnosis):
    result = generate_note(handoff(diagnosis), note_type="attestation")
    assert "@ACKZHYPOTHYROIDISM@" not in result["selected_plan_tokens"]
    assert "@ACKZHYPOTHYROIDISM@" not in result["text"]


def test_repeated_code_and_text_evidence_produce_one_reviewable_diagnosis():
    sheet = handoff("Hypothyroidism [E03.9]\nE039\nHistory of hypothyroidism")
    result = generate_note(sheet, note_type="attestation")
    assert result["selected_plan_tokens"] == ["@ACKZHYPOTHYROIDISM@"]
    assert len([row for row in result["suggestions"] if row["id"] == "hypothyroidism"]) == 1


def test_custom_diagnosis_destination_is_supported():
    sheet = handoff()
    sheet["fields"]["Problem list"] = "E03.1"
    result = generate_note(sheet, settings={"diagnoses_destination": "Problem list"})
    assert "@ACKZHYPOTHYROIDISM@" in result["selected_plan_tokens"]


def test_medication_or_lab_evidence_alone_does_not_create_hypothyroidism(monkeypatch):
    monkeypatch.setattr("note_generator.medication_note_candidates", lambda *args, **kwargs: [
        {"id": "hypothyroidism", "reason": "Synthetic thyroid replacement category"},
    ])
    sheet = handoff()
    sheet["fields"]["FEN / GI"] = "TSH elevated. Thyroid replacement medication."
    result = generate_note(sheet, note_type="attestation")
    assert "@ACKZHYPOTHYROIDISM@" not in result["selected_plan_tokens"]


@pytest.mark.parametrize("note_type", ["progress", "attestation"])
@pytest.mark.parametrize("style,prefix,suffix", [("at", "@", "@"), ("dot", ".", "")])
@pytest.mark.parametrize("selected", [None, [], ["hypothyroidism"]])
def test_both_note_types_end_with_time_phrase_even_when_all_plans_are_removed(note_type, style, prefix, suffix, selected):
    result = generate_note(handoff("E03.9"), note_type=note_type, phrase_style=style, selected_ids=selected)
    token = prefix + "ACKZCRITICALCARETIME" + suffix
    assert result["text"].rstrip().endswith(token)
    assert result["text"].count(token) == 1
    assert token not in result["selected_plan_tokens"]
    paragraphs = [p for p in word_paragraphs(result, note_type) if p]
    assert paragraphs[-1] == token
    assert paragraphs.count(token) == 1
    if selected == []:
        assert result["selected_plan_tokens"] == []
        assert not any("ACKZHYPOTHYROIDISM" in p for p in paragraphs)


@pytest.mark.parametrize("style", ["at", "dot"])
def test_required_phrase_is_deduplicated_and_moved_to_end(style):
    tokens = ["@ACKZCRITICALCARETIME@", "@ACKZSEPSIS@", ".ACKZCRITICALCARETIME"]
    before = list(tokens)
    expected = "@ACKZCRITICALCARETIME@" if style == "at" else ".ACKZCRITICALCARETIME"
    assert with_critical_care_time(tokens, style) == ["@ACKZSEPSIS@", expected]
    assert tokens == before


def test_empty_progress_medication_sections_show_none_in_preview_and_word():
    result = generate_note(handoff(), note_type="progress")
    assert result["text"].splitlines().count("None") == 6
    assert word_paragraphs(result, "progress").count("None") == 6
    for label in ("Drips:", "Scheduled:", "PRNs:"):
        assert label not in result["text"]


def test_attestation_does_not_acquire_medication_sections():
    result = generate_note(handoff("E03.9"), note_type="attestation")
    paragraphs = word_paragraphs(result, "attestation")
    for label in ("Drips:", "Scheduled:", "PRNs:", "None"):
        assert label not in paragraphs
