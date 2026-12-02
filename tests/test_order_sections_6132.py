"""Synthetic section placement and print regressions for active care orders."""
from copy import deepcopy
from datetime import datetime
from html import unescape
from io import BytesIO
import re

import fitz
import pytest
from pypdf import PdfReader

from active_orders import parse_active_orders
from batching import available_handoffs
from capd import parse_capd
from capd_audit import audit_snapshot
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf
from import_review import diagnostic
from lab_windows import EASTERN
from models import SCHEDULE_TITLE, fields_with_medications, new_sheet, new_vault, save_sheet_in
from security import generate_key, open_vault, seal_vault
from test_rooms_infusions import med


NOW = datetime(2026, 12, 2, 15, 30, tzinfo=EASTERN)


def order(name, frequency="Daily", duration="Until Specified"):
    return ("\t" + name + "\n\t\tFrequency: " + frequency
            + "\n\t\tNumber of Occurrences: " + duration + "\n")


def patient(source="", room="P4102"):
    sheet = new_sheet(room)
    if source:
        result = parse_active_orders("Active Orders\n" + source)
        assert not result.error and result.data is not None
        sheet["active_orders"] = result.data
    return sheet


def complete_patient():
    sheet = patient(
        "PT\n" + order("PT eval and treat", "Until therapy completed", "1 Occurrences")
        + "OT\n" + order("OT eval and treat", "Until therapy completed", "1 Occurrences")
        + "Nursing\n" + order("Cornell Assessment of Pediatric Delirium", "Until discontinued")
        + "Imaging\n" + order("XR chest 1 view", "Daily", "7 Days")
        + order("CT head without contrast", "Once", "1 Occurrences")
        + "ECG\n" + order("ECG 12 lead")
        + "Echocardiography\n" + order("Pediatric Transthoracic Echo (TTE)")
        + "Lab\n" + order("Magnesium") + order("BASIC METABOLIC PANEL")
        + order("CBC and differential") + order("HEPARIN LOW MOLECULAR WEIGHT", "q24h")
        + order("Protime-INR"))
    sheet["fields"]["Neurologic"] = "NEURO_NOTE_SENTINEL"
    sheet["fields"]["Respiratory"] = "RESP_NOTE_SENTINEL"
    sheet["medications"] = [
        med("NEURO_MED_SENTINEL", dose="1 mg", route="Enteral", frequency="Daily", rate=""),
        med("RESP_MED_SENTINEL", dose="1 mg", route="Nebulization", frequency="Daily", rate="", section="Respiratory"),
    ]
    sheet["neuro_vitals"]["y"] = parse_capd("CAPD: 0").rows
    return sheet


def plain_output(rendered):
    if isinstance(rendered, bytes):
        rendered = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(rendered)).pages)
    return " ".join(unescape(re.sub(r"<[^>]*>", "", rendered)).split())


@pytest.mark.parametrize("renderer", [handoff_text, handoff_html, handoff_pdf])
def test_orders_follow_the_correct_complete_system_body_once(renderer):
    sheet = complete_patient()
    before = deepcopy(sheet)
    rendered = renderer(sheet, NOW)
    text = plain_output(rendered)
    assert text.count("Neuro Care:") == text.count("PT/OT") == text.count("CAPD screening") == 1
    assert text.count("Imaging:") == text.count("CXR QD x 7 days") == 1
    assert text.index("NEURO_NOTE_SENTINEL") < text.index("Neuro Care:")
    assert text.index("NEURO_MED_SENTINEL") < text.index("Neuro Care:")
    assert text.index("RESP_NOTE_SENTINEL") < text.index("Imaging:")
    assert text.index("RESP_MED_SENTINEL") < text.index("Imaging:")
    assert "CAPD: 0" in text
    assert all(value not in text for value in ("ECG QD", "Echo QD", "CT head"))
    fields = fields_with_medications(sheet)
    assert fields["Neurologic"].endswith("Neuro Care: PT/OT, CAPD screening")
    assert fields["Respiratory"].endswith("Imaging: CXR QD x 7 days")
    assert all(value not in fields[SCHEDULE_TITLE] for value in ("PT/OT", "CAPD screening", "CXR"))
    assert fields[SCHEDULE_TITLE].startswith("CBC QD, BMP QD, Mg QD")
    assert "PT/INR QD" in fields[SCHEDULE_TITLE]
    assert sheet == before


def test_html_and_pdf_place_tail_labels_inside_their_system_columns():
    sheet = complete_patient()
    html = handoff_html(sheet, NOW)
    table = html.split('<table class="systems">', 1)[1].split("</table>", 1)[0]
    cells = re.findall(r"<td>(.*?)</td>", table, re.S)
    assert len(cells) == 7
    assert "<b>Neuro Care:</b> PT/OT, CAPD screening" in cells[1]
    assert "<b>Imaging:</b> CXR QD x 7 days" in cells[2]
    assert "CXR" not in cells[1] and "CAPD screening" not in cells[2]
    with fitz.open(stream=handoff_pdf(sheet, NOW), filetype="pdf") as document:
        assert len(document) == 1
        page = document[0]
        neuro = page.search_for("NEURO_NOTE_SENTINEL")[0]
        resp = page.search_for("RESP_NOTE_SENTINEL")[0]
        care = page.search_for("Neuro Care:")[0]
        imaging = page.search_for("Imaging:")[0]
        assert abs(care.x0 - neuro.x0) < 1 and care.y0 > neuro.y0
        assert abs(imaging.x0 - resp.x0) < 1 and imaging.y0 > resp.y0


@pytest.mark.parametrize("source,label", [
    ("PT\n" + order("PT eval and treat"), "Neuro Care: PT"),
    ("OT\n" + order("OT eval and treat"), "Neuro Care: OT"),
    ("Nursing\n" + order("Cornell Assessment of Pediatric Delirium"), "Neuro Care: CAPD screening"),
    ("Imaging\n" + order("XR chest 2 views", "Once", "1 Occurrences"), "Imaging: CXR 2V x1"),
])
def test_order_only_handoffs_remain_printable_without_an_empty_lab_band(source, label):
    sheet = patient(source)
    assert list(available_handoffs(new_vault(), {sheet["room"]: sheet})) == [sheet["room"]]
    assert not fields_with_medications(sheet)[SCHEDULE_TITLE]
    for renderer in (handoff_text, handoff_html, handoff_pdf):
        text = plain_output(renderer(sheet, NOW))
        assert label in text
        assert SCHEDULE_TITLE.casefold() not in text.casefold()


@pytest.mark.parametrize("mode", ["absent", "empty", "failed"])
def test_absent_or_failed_orders_do_not_emit_system_labels_or_stale_orders(mode):
    sheet = complete_patient()
    if mode == "absent":
        sheet.pop("active_orders")
    elif mode == "empty":
        sheet["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": False}
    else:
        sheet["import_warnings"]["ah"] = [diagnostic("ah", "section_parse_failed", action="active_orders_hidden")]
    for renderer in (handoff_text, handoff_html, handoff_pdf):
        text = plain_output(renderer(sheet, NOW))
        assert all(value not in text for value in ("Neuro Care:", "Imaging:", "PT/OT", "CAPD screening", "CXR QD"))
        assert "NEURO_MED_SENTINEL" in text and "RESP_MED_SENTINEL" in text
        assert "CAPD: 0" in text
        if mode == "failed":
            assert "Active orders not imported. Review needed." in text


def test_legacy_snapshot_without_therapy_key_and_audit_survive_archive_roundtrip():
    sheet = patient("Nursing\n" + order("Cornell Assessment of Pediatric Delirium"))
    assert "therapy_orders" not in sheet["active_orders"]
    sheet["neuro_vitals"]["y"] = parse_capd("CAPD: 0").rows
    key = generate_key()
    restored = open_vault(seal_vault(save_sheet_in(new_vault(), sheet), key), key)["rooms"][sheet["room"]]
    before = audit_snapshot([restored], NOW)
    fields = fields_with_medications(restored)
    assert fields["Neurologic"].endswith("Neuro Care: CAPD screening")
    assert "PT/OT" not in fields["Neurologic"] and not fields[SCHEDULE_TITLE]
    handoff_pdf(restored, NOW)
    assert audit_snapshot([restored], NOW) == before
    assert before["ordered"] == before["documented"] == before["eligible"] == 1


def test_combined_pdf_keeps_each_rooms_system_orders_separate():
    first = complete_patient()
    second = patient("OT\n" + order("OT eval and treat"), room="P4104")
    pdf = PdfReader(BytesIO(handoffs_pdf([first, second], NOW)))
    assert len(pdf.pages) == 2
    first_text = " ".join(pdf.pages[0].extract_text().split())
    second_text = " ".join(pdf.pages[1].extract_text().split())
    assert "PT/OT, CAPD screening" in first_text and "CXR QD x 7 days" in first_text
    assert "Neuro Care: OT" in second_text
    assert "CAPD screening" not in second_text and "Imaging:" not in second_text
    assert "CXR" not in second_text and SCHEDULE_TITLE not in second_text
