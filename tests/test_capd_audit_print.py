"""Audit only successful full-census lazy downloads, using synthetic storage."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import BytesIO
import time

import pytest
from pypdf import PdfReader

import lab_windows
from capd_audit import audit_snapshot
from lab_windows import display_clock
from models import new_vault, save_sheet_in
from test_callbacks import app
from test_capd_audit import AM, sheet
from test_room_replacement import Store
from test_ui_smoke import equip


PDF = b"%PDF-SYNTHETIC-TEST"


class Collector:
    def __init__(self):
        self.records = []
        self.closed = False
        self.fail = False

    def submit(self, record):
        if self.fail:
            raise RuntimeError("Synthetic recorder failure")
        if self.closed:
            return False
        self.records.append(deepcopy(record))
        return True


def seed(app, monkeypatch, *, count=2, source=None):
    source = source or [sheet(index, capd=0 if index == 0 else None) for index in range(count)]
    vault = new_vault()
    for patient in source:
        vault = save_sheet_in(vault, patient)
    ss = app.st.session_state
    ss.update(vault=vault, vault_sha="old-sha", drafts={}, base_sheets={}, page="Print all")
    store = Store(vault)
    collector, captured = Collector(), []

    def recorder_for(current_store):
        captured.append(current_store)
        return collector

    monkeypatch.setattr(app, "session_capd_audit_recorder", recorder_for)
    return ss, list(vault["rooms"].values()), store, collector, captured


def render_print_all(app, monkeypatch, store):
    equip(app, monkeypatch)
    callbacks = []

    def capture(label, data, *args, **kwargs):
        callbacks.append((label, data, kwargs))

    # The broad smoke stub eagerly executes data callbacks. Real rendering
    # must keep this callable lazy until the user clicks Download.
    app.st.download_button = capture
    app.print_all_page(store)
    return callbacks


def test_rendering_the_full_list_creates_no_audit_record_or_pdf(app, monkeypatch):
    ss, patients, store, collector, captured = seed(app, monkeypatch)
    with display_clock(AM):
        callbacks = render_print_all(app, monkeypatch, store)
    assert len(callbacks) == 1
    assert callable(callbacks[0][1])
    assert callbacks[0][2]["disabled"] is False
    assert captured == [store]
    assert collector.records == []
    assert store.calls == []
    assert app.session_pdf_cache().stats["builds"] == 0


def test_preparation_builds_the_packet_without_recording_audit(app, monkeypatch):
    ss, patients, store, collector, captured = seed(app, monkeypatch)
    with display_clock(AM):
        app.prepare_print_packet(patients, store, target_pages=1,
                                 save_statuses={}, signature="synthetic")
    assert ss[app.PREPARATION_KEY]["count"] == 2
    assert app.session_pdf_cache().stats["builds"] == 2
    assert captured == [] and collector.records == []
    assert store.calls == []


def test_explicit_am_full_census_callback_records_only_after_generation(app, monkeypatch):
    ss, patients, store, collector, captured = seed(app, monkeypatch)
    generated = []

    def generate():
        assert collector.records == []
        generated.append(True)
        return PDF

    callback = app.handoff_download(patients, store, _generate=generate, audit_full_census=True)
    assert captured == [store] and collector.records == [] and generated == []
    with display_clock(AM):
        assert callback() == PDF
    assert generated == [True]
    assert collector.records == [audit_snapshot(patients, AM)]
    assert not ss["capd_audit_capture_failed"].is_set()
    assert store.calls == []


@pytest.mark.parametrize("hour", [12, 16, 23])
def test_noon_or_afternoon_full_census_download_does_not_record(app, monkeypatch, hour):
    _, patients, store, collector, _ = seed(app, monkeypatch)
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    with display_clock(AM.replace(hour=hour)):
        assert callback() == PDF
    assert collector.records == []


@pytest.mark.parametrize("hour,minute,second,microsecond", [
    (0, 0, 0, 0),
    (11, 59, 59, 999999),
])
def test_successful_full_census_download_records_at_both_morning_boundaries(
        app, monkeypatch, hour, minute, second, microsecond):
    _, patients, store, collector, _ = seed(app, monkeypatch)
    instant = AM.replace(hour=hour, minute=minute, second=second, microsecond=microsecond)
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    with display_clock(instant):
        assert callback() == PDF
    assert collector.records == [audit_snapshot(patients, instant)]


@pytest.mark.parametrize("selection", ["single", "partial", "all_without_opt_in"])
def test_default_download_paths_do_not_record_audit(app, monkeypatch, selection):
    _, patients, store, collector, captured = seed(app, monkeypatch, count=3)
    chosen = patients[:1] if selection == "single" else patients[:2] if selection == "partial" else patients
    callback = app.handoff_download(chosen, store, _generate=lambda: PDF)
    with display_clock(AM):
        assert callback() == PDF
    assert captured == [] and collector.records == []


def test_one_patient_full_census_is_eligible_for_recording(app, monkeypatch):
    _, patients, store, collector, _ = seed(app, monkeypatch, count=1)
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    with display_clock(AM):
        assert callback() == PDF
    assert collector.records[0]["census"] == 1
    assert collector.records[0]["eligible"] == collector.records[0]["documented"] == 1


@pytest.mark.parametrize("count,selected_count,expected", [(2, 2, True), (2, 1, False), (1, 1, True)])
def test_print_all_ui_opts_in_only_for_the_entire_current_census(app, monkeypatch, count, selected_count, expected):
    ss, patients, store, collector, _ = seed(app, monkeypatch, count=count)
    rooms = [patient["room"] for patient in patients]
    ss.update(print_room_options=rooms, print_rooms=rooms[:selected_count])
    calls = []
    original = app.handoff_download

    def capture(*args, **kwargs):
        calls.append(kwargs.get("audit_full_census", False))
        return original(*args, **kwargs)

    monkeypatch.setattr(app, "handoff_download", capture)
    render_print_all(app, monkeypatch, store)
    assert calls == [expected]
    assert collector.records == []


@pytest.mark.parametrize("failure", ["pdf", "guard", "expired", "cancelled"])
def test_failed_download_does_not_record(app, monkeypatch, failure):
    ss, patients, store, collector, _ = seed(app, monkeypatch)
    generated = []

    def generate():
        generated.append(True)
        if failure == "pdf":
            raise ValueError("Synthetic PDF failure")
        return PDF

    if failure == "expired":
        monkeypatch.setattr(app, "download_deadline", lambda: time.monotonic() - 1)
    callback = app.handoff_download(patients, store, _generate=generate, audit_full_census=True)
    if failure == "guard":
        store.vault["reset_generation"] = "different-census"
    elif failure == "cancelled":
        app.download_revocation().set()
    with display_clock(AM), pytest.raises(ValueError):
        callback()
    assert generated == ([True] if failure == "pdf" else [])
    assert collector.records == []
    assert not ss["capd_audit_capture_failed"].is_set()


def test_new_patient_after_preparation_invalidates_full_census_audit(app, monkeypatch):
    _, patients, store, collector, _ = seed(app, monkeypatch)
    with display_clock(AM):
        app.prepare_print_packet(patients, store, target_pages=1,
                                 save_statuses={}, signature="synthetic")
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    store.vault = save_sheet_in(store.vault, sheet(99))
    with display_clock(AM), pytest.raises(ValueError, match="patient list changed"):
        callback()
    assert collector.records == []


@pytest.mark.parametrize("change", ["selected_patient", "added_patient"])
def test_post_generation_guard_failure_prevents_audit(app, monkeypatch, change):
    _, patients, store, collector, _ = seed(app, monkeypatch)

    def generate():
        if change == "selected_patient":
            store.vault["rooms"][patients[0]["room"]]["fields"]["Diagnoses"] = "CHANGED_SYNTHETIC"
        else:
            store.vault = save_sheet_in(store.vault, sheet(99))
        return PDF

    callback = app.handoff_download(patients, store, _generate=generate, audit_full_census=True)
    with display_clock(AM), pytest.raises(ValueError, match="patient list changed"):
        callback()
    assert collector.records == []


def test_audited_worker_uses_captured_objects_without_session_state(app, monkeypatch):
    _, patients, store, collector, captured = seed(app, monkeypatch)
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    assert captured == [store]
    monkeypatch.setattr(app.st, "session_state", None)
    with display_clock(AM):
        assert callback() == PDF
    assert collector.records == [audit_snapshot(patients, AM)]


def test_pdf_and_sbs_eligibility_share_one_frozen_clock(app, monkeypatch):
    source = [sheet(0, capd=0, sbs=-2, when=AM - timedelta(hours=48))]
    _, patients, store, collector, _ = seed(app, monkeypatch, source=source)
    moments = []

    class MovingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = AM.astimezone(timezone.utc) + timedelta(hours=len(moments))
            moments.append(value)
            return value.astimezone(tz) if tz is not None else value.replace(tzinfo=None)

    callback = app.handoff_download(patients, store, audit_full_census=True)
    monkeypatch.setattr(lab_windows, "datetime", MovingClock)
    payload = callback()
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(payload)).pages)
    assert "SBS: -2 [11/29/2026 09:00]" in text
    assert collector.records[0]["eligible"] == 0
    assert collector.records[0]["printed_at"] == AM.astimezone(timezone.utc).isoformat(timespec="microseconds")
    assert moments == [AM.astimezone(timezone.utc)]


@pytest.mark.parametrize("failure", ["count", "submit", "closed"])
def test_audit_failure_keeps_pdf_available_and_sets_capture_failure(app, monkeypatch, failure):
    ss, patients, store, collector, _ = seed(app, monkeypatch)
    if failure == "count":
        def fail_count(*args, **kwargs):
            raise ValueError("Synthetic count failure")
        monkeypatch.setattr(app, "audit_snapshot", fail_count)
    elif failure == "submit":
        collector.fail = True
    else:
        collector.closed = True
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    with display_clock(AM):
        assert callback() == PDF
    assert collector.records == []
    assert ss["capd_audit_capture_failed"].is_set()


def test_successful_retry_clears_capture_failure(app, monkeypatch):
    ss, patients, store, collector, _ = seed(app, monkeypatch)
    collector.fail = True
    callback = app.handoff_download(patients, store, _generate=lambda: PDF, audit_full_census=True)
    with display_clock(AM):
        assert callback() == PDF
        assert ss["capd_audit_capture_failed"].is_set()
        collector.fail = False
        assert callback() == PDF
    assert not ss["capd_audit_capture_failed"].is_set()
    assert len(collector.records) == 1
