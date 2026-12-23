"""Synthetic section O checks for the HMPV display label."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_text, handoffs_pdf
from face_page_screening import face_screening
from importing import import_replacement
from lab_windows import EASTERN
from models import new_sheet, new_vault, validate_sheet
from note_findings import clinical_note_candidates
from safety_cover_render import safety_cover_html
from viral import parse_viral_panel, positive_names, viral_text


NOW = datetime(2026, 12, 15, 12, tzinfo=EASTERN)
DAY = "12/14/2026"
PREVIOUS = "12/13/2026"


def source(*rows):
    return "Respiratory Viral Panel:\nLab Results\nComponent\tValue\tDate\n" + "\n".join(
        "\t" + "\t".join(row) for row in rows)


def panel(*rows):
    result = parse_viral_panel(source(*rows))
    assert not result.error
    return result.data


def face(data):
    return face_screening({"viral_panel": data}, NOW)["rvp"]


@pytest.mark.parametrize("label", [
    "HUMMETARNA", "hummetarna", "Human metapneumovirus", "Human Metapneumovirus RNA",
    "HMPV", "hMPV",
])
def test_accepted_names_preserve_the_source(label):
    parsed = parse_viral_panel(source((label, "Detected (A)", DAY)))
    assert not parsed.error and not parsed.issues
    row, = parsed.data["rows"]
    assert (row["component"], row["result"], row["date"]) == (label, "Detected (A)", DAY)
    assert row["name"] == "HMPV"
    assert viral_text(parsed.data) == "Rapid Viral Panel: HMPV"
    assert face(parsed.data) == "HMPV"


@pytest.mark.parametrize("status, expected", [
    ("Not Detected", "Neg"), ("Not Detected (A)", "Neg"), ("Negative", "Neg"),
    ("Pending", "Pending"), ("Indeterminate", "Indet"), ("Positive control", "?"),
])
def test_nonpositive_is_not_listed(status, expected):
    data = panel(("HUMMETARNA", status, DAY))
    assert viral_text(data) == ""
    assert face(data) == expected


@pytest.mark.parametrize("name", ["HUMMETARNA", "Human metapneumovirus", "hMPV"])
def test_previous_names_and_edited_values(name):
    data = panel(("HUMMETARNA", "Positive", DAY))
    data["rows"][0]["name"] = name
    saved = deepcopy(data)
    assert positive_names(data) == ["HMPV"] and face(data) == "HMPV"
    assert data == saved
    data["rows"][0]["name"] = "Custom target"
    assert positive_names(data) == ["Custom target"] and face(data) == "Custom target"
    data["rows"][0]["include"] = False
    assert not viral_text(data) and face(data) == "-"


@pytest.mark.parametrize("name", ["HUMMETARNA", "HMPV", "Human metapneumovirus"])
@pytest.mark.parametrize("status", ["Not Detected", "Pending"])
def test_later_results_do_not_revive_an_older_positive(name, status):
    data = panel(("HUMMETARNA", "Detected", PREVIOUS), (name, status, DAY))
    assert not positive_names(data) and "HMPV" not in face(data)
    data["rows"][-1]["include"] = False
    assert not positive_names(data) and face(data) == "-"


def test_conflicting_text_and_code_do_not_create_a_positive():
    result = parse_viral_panel(source(("HUMMETARNA", "Detected", DAY), ("HMPV", "Negative", DAY)))
    assert any("HMPV" in message and "conflict" in message for message in result.issues)
    assert not positive_names(result.data) and face(result.data) == "?"


def test_mixed_results_deduplicate_and_keep_other_targets_separate():
    data = panel(("RESPSYNVRNA", "Detected", DAY), ("HUMMETARNA", "Detected", DAY),
                 ("HUMRHINENRNA", "Detected", DAY), ("HMPV", "Positive", DAY))
    assert positive_names(data) == ["RSV", "HMPV", "Rhinovirus/enterovirus"]
    assert face(data) == "RSV, HMPV, Rhino/entero"


def test_unrelated_local_code_is_not_expanded():
    result = parse_viral_panel(source(("HUMMETARNA_OTHER", "Detected", DAY)))
    assert result.issues
    assert positive_names(result.data) == ["HUMMETARNA_OTHER"]


def test_positive_panel_prints_on_both_pages_without_an_automatic_plan():
    text = source(("ADENOVIRDNA", "Not Detected", DAY), ("HUMRHINENRNA", "Not Detected", DAY),
                  ("HUMMETARNA", "Detected (A)", DAY))
    result = import_replacement("P4101", "oooooooo\n" + text + "\noooooooo", new_vault()["settings"])
    assert result.sheet and not result.errors
    sheet = result.sheet
    validate_sheet(sheet)
    assert not any("no display-name alias" in message for message in result.notices)
    assert "Rapid Viral Panel: HMPV" in handoff_text(sheet, NOW)
    assert "Rapid Viral Panel: <b>HMPV</b>" in handoff_html(sheet, NOW)
    assert '<td class="face-rvp">HMPV</td>' in safety_cover_html([sheet], NOW)
    pages = PdfReader(BytesIO(handoffs_pdf([sheet], NOW))).pages
    assert len(pages) == 2
    for page in pages:
        output = page.extract_text()
        assert output.count("HMPV") == 1 and "HUMMETARNA" not in output
    assert clinical_note_candidates(sheet, as_of=NOW)["candidates"] == []
    assert "HMPV" not in handoff_text(new_sheet("P4102"), NOW)
