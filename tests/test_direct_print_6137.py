"""Direct saved-handoff printing and the explicit save-to-print workflow.

All records are synthetic. The UI stub captures lazy download callbacks so
these tests exercise actual PDF generation only when a download is invoked.
"""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from capd_audit import audit_snapshot
from github_store import StorageError
from lab_windows import display_clock
from print_feedback import PREPARATION_KEY
from test_callbacks import app
from test_capd_audit import AM
from test_capd_audit_print import seed as audit_seed
from test_print_feedback import seed
from test_room_replacement import Store
from test_ui_smoke import equip


def render(app, monkeypatch, store=None):
    equip(app, monkeypatch)
    downloads, errors = [], []

    def capture(label, data, *args, **kwargs):
        downloads.append((label, data, kwargs))

    app.st.download_button = capture
    app.st.error = errors.append
    app.print_all_page(store)
    return downloads, errors


def pdf_text(payload):
    reader = PdfReader(BytesIO(payload))
    text = "\n".join(page.extract_text() for page in reader.pages)
    return reader, "".join(text.split())


def test_cold_direct_print_uses_saved_records_and_reuses_bodies_without_requiring_prepare(app, monkeypatch):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss["vault"]["rooms"]["P4102"]["fields"]["Diagnoses"] = "LATEST_SAVED_FIRST_HANDOFF"
    ss["vault"]["rooms"]["P4104"]["fields"]["Diagnoses"] = "LATEST_SAVED_SECOND_HANDOFF"
    ss.update(drafts={}, base_sheets={})
    before = deepcopy(ss["vault"])
    store = Store(before)
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)

    downloads, errors = render(app, monkeypatch, store)
    assert not errors and len(downloads) == 1
    label, callback, options = downloads[0]
    assert label == "Print saved handoffs (PDF)" and options["disabled"] is False
    assert callable(callback) and PREPARATION_KEY not in ss
    cache = app.session_pdf_cache()
    assert cache.stats["builds"] == 0 and not store.calls

    reader, text = pdf_text(callback())
    assert len(reader.pages) == 3
    assert "PICU Face Page" in reader.pages[0].extract_text()
    assert "LATEST_SAVED_FIRST_HANDOFF" in text
    assert "LATEST_SAVED_SECOND_HANDOFF" in text
    assert cache.stats["builds"] == 2
    assert ss["vault"] == before and not store.calls
    assert PREPARATION_KEY not in ss

    hits = cache.stats["hits"]
    assert callback().startswith(b"%PDF-")
    assert cache.stats["builds"] == 2 and cache.stats["hits"] > hits

    ss["print_rooms"] = ["P4104"]
    downloads, errors = render(app, monkeypatch, store)
    assert not errors and downloads[0][2]["disabled"] is False
    reader, text = pdf_text(downloads[0][1]())
    assert len(reader.pages) == 2
    assert "PICU Face Page" in reader.pages[0].extract_text()
    assert "LATEST_SAVED_SECOND_HANDOFF" in text
    assert "LATEST_SAVED_FIRST_HANDOFF" not in text
    assert cache.stats["builds"] == 2


@pytest.mark.parametrize("change", ["saved_edit", "census_reset", "expired"])
def test_unprepared_ui_download_still_checks_shared_state_and_session(app, monkeypatch, change):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss.update(drafts={}, base_sheets={})
    store = Store(ss["vault"])
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)
    deadline = app.download_deadline()
    downloads, errors = render(app, monkeypatch, store)
    assert not errors and downloads[0][2]["disabled"] is False
    if change == "saved_edit":
        store.vault["rooms"]["P4102"]["fields"]["Diagnoses"] = "OTHER_SESSION_SAVED_EDIT"
    elif change == "census_reset":
        store.vault["reset_generation"] = "different-current-census"
    else:
        monkeypatch.setattr("census_guard.time.monotonic", lambda: deadline + 1)
    with pytest.raises(ValueError, match="patient list changed|session expired"):
        downloads[0][1]()
    assert app.session_pdf_cache().stats["builds"] == 0


def test_successful_reload_recovers_direct_print_without_reviving_the_old_download(app, monkeypatch):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss.update(drafts={}, base_sheets={})
    store = Store(ss["vault"])
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)
    downloads, errors = render(app, monkeypatch, store)
    assert not errors
    old_callback = downloads[0][1]
    old_event = app.download_revocation()
    store.vault["rooms"]["P4102"]["fields"]["Diagnoses"] = "NEWLY_SAVED_HANDOFF"
    with pytest.raises(ValueError, match="patient list changed"):
        old_callback()
    assert old_event.is_set()
    ss[PREPARATION_KEY] = {"signature": "old-preparation"}

    assert app.reload_archive(store) is True
    assert app.download_revocation() is not old_event
    assert not app.download_revocation().is_set()
    assert PREPARATION_KEY not in ss
    downloads, errors = render(app, monkeypatch, store)
    assert not errors
    _, text = pdf_text(downloads[0][1]())
    assert "NEWLY_SAVED_HANDOFF" in text
    with pytest.raises(ValueError, match="download was cleared"):
        old_callback()


def test_failed_reload_keeps_old_download_cancelled(app, monkeypatch):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss.update(drafts={}, base_sheets={})
    store = Store(ss["vault"])
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)
    downloads, _ = render(app, monkeypatch, store)
    event = app.download_revocation()
    event.set()
    before = deepcopy(ss["vault"])

    def failed_load():
        raise StorageError("Synthetic unavailable archive")

    monkeypatch.setattr(store, "load", failed_load)
    assert app.reload_archive(store) is False
    assert app.download_revocation() is event and event.is_set()
    assert ss["vault"] == before
    with pytest.raises(ValueError, match="download was cleared"):
        downloads[0][1]()


def test_save_and_go_to_print_captures_pending_field_saves_other_drafts_and_prepares_after_navigation(app, monkeypatch):
    ss, _, _, _, feedback = seed(app, monkeypatch)
    ss.update(current_room="P4102", room_choice="P4102", page="Handoff",
              active_workspace="Handoff", print_room_options=["P4102", "P4104"],
              print_rooms=["P4102"])
    key = app.edit_key(ss["drafts"]["P4102"], "Neurologic")
    ss[key] = "JUST_BLURRED_CURRENT_EDIT"
    ss["drafts"]["P4104"]["fields"]["Respiratory"] = "OTHER_OPEN_DRAFT_EDIT"
    store = Store(ss["vault"])
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda store: None)
    warm_calls = []
    monkeypatch.setattr(app, "warm_handoff_pdf", lambda sheet: warm_calls.append(sheet["room"]))

    assert app.save_and_go_to_print(store) is True
    assert ss["page"] == ss["active_workspace"] == "Print all"
    assert ss["print_prepare_on_open"] is True
    assert "print_rooms" not in ss and "print_room_options" not in ss
    assert key not in ss and not warm_calls
    assert ss["vault"]["rooms"]["P4102"]["fields"]["Neurologic"] == "JUST_BLURRED_CURRENT_EDIT"
    assert ss["vault"]["rooms"]["P4104"]["fields"]["Respiratory"] == "OTHER_OPEN_DRAFT_EDIT"
    assert store.vault["rooms"] == ss["vault"]["rooms"] == ss["drafts"] == ss["base_sheets"]
    assert app.session_pdf_cache().stats["builds"] == 0
    assert not feedback.events

    saved = deepcopy(ss["vault"])
    downloads, errors = render(app, monkeypatch, store)
    assert not errors and downloads[0][2]["disabled"] is False
    assert "print_prepare_on_open" not in ss
    assert ss["print_rooms"] == ["P4102", "P4104"]
    assert ss[PREPARATION_KEY]["count"] == 2
    assert app.session_pdf_cache().stats["builds"] == 2
    assert any(event[0] == "spinner" for event in feedback.events)
    assert ss["vault"] == saved

    events = deepcopy(feedback.events)
    render(app, monkeypatch, store)
    assert feedback.events == events
    assert app.session_pdf_cache().stats["builds"] == 2
    assert ss["vault"] == saved


@pytest.mark.parametrize("dirty_room", ["P4102", "P4104"])
def test_failed_save_and_go_keeps_editor_values_and_does_not_schedule_preparation(app, monkeypatch, dirty_room):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss.update(current_room="P4102", room_choice="P4102", page="Handoff", active_workspace="Handoff")
    key = app.edit_key(ss["drafts"]["P4102"], "Neurologic")
    if dirty_room == "P4102":
        ss[key] = "UNSAVED_PENDING_WIDGET"
    else:
        ss["drafts"][dirty_room]["fields"]["Neurologic"] = "UNSAVED_OTHER_ROOM"
    before = deepcopy(ss["vault"])
    drafts = deepcopy(ss["drafts"])
    store = Store(before, failure=RuntimeError("Synthetic connection failure"))

    assert app.save_and_go_to_print(store) is False
    assert ss["page"] == ss["active_workspace"] == "Handoff"
    assert "print_prepare_on_open" not in ss and PREPARATION_KEY not in ss
    assert ss["vault"] == before and ss["drafts"] == drafts
    assert ss["notice"][0] == "error"
    if dirty_room == "P4102":
        assert ss[key] == "UNSAVED_PENDING_WIDGET"
    assert app.session_pdf_cache().stats["builds"] == 0


def test_failed_requested_preparation_is_consumed_once_and_direct_retry_remains_available(app, monkeypatch):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss["print_prepare_on_open"] = True
    calls = []

    def fail_preparation(*args, **kwargs):
        calls.append(True)
        raise RuntimeError("Synthetic PDF preparation failure")

    monkeypatch.setattr(app, "prepare_print_packet", fail_preparation)
    downloads, errors = render(app, monkeypatch)
    assert calls == [True] and errors
    assert "print_prepare_on_open" not in ss and PREPARATION_KEY not in ss
    assert downloads[0][2]["disabled"] is False
    downloads, errors = render(app, monkeypatch)
    assert calls == [True] and not errors
    assert downloads[0][1]().startswith(b"%PDF-")


def test_reset_discards_pending_preparation_request(app, monkeypatch):
    ss, _, _, _, _ = seed(app, monkeypatch)
    ss["print_prepare_on_open"] = True
    app.discard_all_handoff_state()
    assert "print_prepare_on_open" not in ss
    assert PREPARATION_KEY not in ss


@pytest.mark.parametrize("selected_count", [1, 2])
def test_direct_ui_download_records_morning_audit_only_for_the_full_census(app, monkeypatch, selected_count):
    ss, patients, store, collector, _ = audit_seed(app, monkeypatch)
    rooms = [patient["room"] for patient in patients]
    ss.update(print_room_options=rooms, print_rooms=rooms[:selected_count])
    with display_clock(AM):
        downloads, errors = render(app, monkeypatch, store)
        assert not errors and not collector.records
        assert PREPARATION_KEY not in ss
        assert app.session_pdf_cache().stats["builds"] == 0
        assert downloads[0][2]["disabled"] is False
        reader, _ = pdf_text(downloads[0][1]())
    assert len(reader.pages) == selected_count + 1
    assert "PICU Face Page" in reader.pages[0].extract_text()
    expected = [audit_snapshot(patients, AM)] if selected_count == len(patients) else []
    assert collector.records == expected
