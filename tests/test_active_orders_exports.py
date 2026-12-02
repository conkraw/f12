"""Synthetic end-to-end order schedules, archive compatibility, and print output."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO

import pytest
from pypdf import PdfReader

from active_orders import parse_active_orders
from batching import available_handoffs
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf, print_fit_report
from import_review import diagnostic
from importing import import_replacement
from lab_windows import EASTERN, display_clock
from models import SCHEDULE_TITLE, new_sheet, new_vault, save_sheet_in, validate_sheet
from pdf_cache import SessionPdfCache, cached_handoffs_pdf
from security import generate_key, open_vault, seal_vault
from test_callbacks import app, open_room


NOW = datetime(2026, 12, 1, 16, 30, tzinfo=EASTERN)
REPORT = """Active Orders
Imaging
\tXR chest 1 view
\t\tFrequency: Daily
\t\tNumber of Occurrences: 7 Days
Lab
\tCBC and differential
\t\tFrequency: Daily
\t\tNumber of Occurrences: Until Specified
\tBASIC METABOLIC PANEL
\t\tFrequency: Daily
\t\tNumber of Occurrences: Until Specified
\tBLOOD GAS, VENOUS
\t\tFrequency: q12h
\t\tNumber of Occurrences: Until Specified
\tMagnesium
\t\tFrequency: Daily
\t\tNumber of Occurrences: Until Specified
Nursing
\tCornell Assessment of Pediatric Delirium
\t\tFrequency: Until discontinued
\t\tNumber of Occurrences: Until Specified
\t\tOrder Comments: bid (4a - 4p), +/- 2 hours
"""


def scheduled_sheet(room="P4102"):
    sheet = new_sheet(room)
    sheet["fields"]["Diagnoses"] = "SYNTHETIC TEST HANDOFF"
    sheet["fields"]["Goals / Follow-up"] = "LEGACY_GOALS_SENTINEL"
    sheet["active_orders"] = parse_active_orders(REPORT).data
    validate_sheet(sheet)
    return sheet


def pdf_text(data):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)


@pytest.mark.parametrize("renderer", [handoff_html, handoff_text, handoff_pdf])
def test_schedule_replaces_goals_in_each_export(renderer):
    sheet = scheduled_sheet()
    before = deepcopy(sheet)
    result = renderer(sheet, NOW)
    text = pdf_text(result) if isinstance(result, bytes) else result
    assert SCHEDULE_TITLE.casefold() in text.casefold()
    for value in ("CXR QD x 7 days", "CBC QD", "BMP QD", "VBG Q12", "Mg QD", "CAPD screening"):
        assert value in text
    assert "Goals / Follow-up" not in text
    assert "LEGACY_GOALS_SENTINEL" not in text
    assert "Until discontinued" not in text and "4a - 4p" not in text
    assert sheet == before


@pytest.mark.parametrize("target", [1, 2])
def test_long_handoff_retains_all_schedule_lines_on_continuation(target):
    sheet = scheduled_sheet()
    sheet["fields"]["Neurologic"] = "\n".join("NEURO_LINE_" + str(i) for i in range(150))
    result = handoff_pdf(sheet, NOW, target_pages=target)
    text = pdf_text(result)
    assert len(PdfReader(BytesIO(result)).pages) > 1
    assert "NEURO_LINE_149" in text
    assert "CXR QD x 7 days" in text and "CAPD screening" in text
    assert "LEGACY_GOALS_SENTINEL" not in text
    with display_clock(NOW):
        report = print_fit_report(sheet, target_pages=target)
    assert report["goals_omitted"] is False


def test_print_packet_does_not_mix_schedules_between_rooms():
    first, second = scheduled_sheet(), scheduled_sheet("P4104")
    second["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": False}
    result = PdfReader(BytesIO(handoffs_pdf([first, second], NOW)))
    assert len(result.pages) == 2
    assert "CAPD screening" in result.pages[0].extract_text()
    assert "CAPD screening" not in result.pages[1].extract_text()
    assert "CXR QD" not in result.pages[1].extract_text()


def test_changed_schedule_and_capd_order_invalidate_print_cache():
    sheet = scheduled_sheet()
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([sheet], cache, NOW)
    sheet["active_orders"]["rows"][0]["frequency"] = "q12h"
    sheet["active_orders"]["capd_ordered"] = False
    second = cached_handoffs_pdf([sheet], cache, NOW)
    assert cache.stats["builds"] == 2
    assert "CXR QD x 7 days" in pdf_text(first)
    assert "CXR Q12 x 7 days" in pdf_text(second)
    assert "CAPD screening" not in pdf_text(second)
    cached_handoffs_pdf([sheet], cache, NOW)
    assert cache.stats["builds"] == 2


def test_failed_ah_import_hides_stale_schedule_even_before_review():
    sheet = scheduled_sheet()
    sheet["import_warnings"]["ah"] = [diagnostic("ah", "section_parse_failed", action="active_orders_hidden")]
    text = handoff_text(sheet, NOW)
    assert "Active orders not imported. Review needed." in text
    assert "CXR QD" not in text and "CAPD screening" not in text


def test_active_orders_only_handoff_is_counted_for_print_all():
    sheet = new_sheet("P4102")
    sheet["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": True}
    assert list(available_handoffs(new_vault(), {sheet["room"]: sheet})) == ["P4102"]


def test_new_and_legacy_handoffs_roundtrip_in_existing_encrypted_archive():
    current = scheduled_sheet()
    legacy = new_sheet("P4104")
    vault = save_sheet_in(save_sheet_in(new_vault(), current), legacy)
    key = generate_key()
    token = seal_vault(vault, key)
    restored = open_vault(token, key)
    assert restored == vault
    assert b"Cornell" not in token and b"CAPD" not in token
    assert restored["rooms"]["P4104"].get("active_orders") is None


def test_full_replacement_updates_orders_without_retaining_comments():
    text = "aaaaaaaa\nDiagnoses:\nSYNTHETIC NEW\naaaaaaaa\n" + "ah" * 12 + "\n" + REPORT + "ah" * 12
    result = import_replacement("P4102", text, new_vault()["settings"])
    assert result.sheet is not None
    assert result.sheet["active_orders"]["capd_ordered"] is True
    assert "Order Comments" not in str(result.sheet)
    assert "LEGACY_GOALS_SENTINEL" not in str(result.sheet)


def test_schedule_tab_shows_only_labs_and_unknown_source(app, monkeypatch):
    events = []
    for name in ("subheader", "caption", "text", "info", "warning"):
        monkeypatch.setattr(app.st, name, lambda value, kind=name: events.append((kind, value)), raising=False)
    app.active_orders_editor(scheduled_sheet())
    shown = "\n".join(value for kind, value in events if kind == "text")
    assert shown == "CBC QD, BMP QD, Mg QD, VBG Q12"
    assert all(value not in shown for value in ("CXR", "CAPD screening", "PT/OT"))
    events.clear()
    app.active_orders_editor(new_sheet("P4102"))
    assert any(kind == "info" and "Active IP Orders" in value for kind, value in events)


def test_native_import_callback_saves_active_orders_with_the_handoff(app):
    open_room(app)
    app.st.session_state["paste"] = "ah" * 12 + "\n" + REPORT + "ah" * 12
    app.create_handoff(None)
    saved = app.st.session_state["vault"]["rooms"]["P4102"]
    assert saved["active_orders"]["capd_ordered"] is True
    assert len(saved["active_orders"]["rows"]) == 5
    assert app.st.session_state["paste"] == ""
