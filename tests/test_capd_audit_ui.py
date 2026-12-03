"""Audit UI behavior with synthetic counts and no HTTP or background writes.

These tests exercise the page and fragment functions with a widget stub.
They do not claim to emulate a browser or a physical printer.
"""
from copy import deepcopy
from contextlib import nullcontext
import csv
from datetime import datetime, timezone
from io import StringIO
from threading import Event
from types import SimpleNamespace

import pytest

from github_store import StorageError
from lab_windows import EASTERN
from test_callbacks import app


COLUMNS = ["Date", "Patient census", "Eligible for CAPD", "CAPD documented",
           "Nursing documentation compliance", "Orders assessed", "CAPD orders",
           "Physician order compliance"]


def record(day="2026-12-01", eligible=10, documented=5):
    stamp = datetime.fromisoformat(day).replace(hour=21, tzinfo=timezone.utc)
    return {"date": day, "printed_at": stamp.isoformat(timespec="microseconds"),
            "census": 10, "eligible": eligible, "documented": documented}


class RerunRequested(RuntimeError):
    pass


class AuditUI:
    def __init__(self, app, monkeypatch):
        self.app = app
        self.events = []
        self.clicks = set()
        self.selections = {}
        self.tables = []
        self.downloads = []
        self.reruns = 0
        for name in ("title", "subheader", "caption", "info", "warning", "error"):
            monkeypatch.setattr(app.st, name,
                                lambda text, kind=name, **kwargs: self.events.append((kind, text)),
                                raising=False)
        for name in ("button", "selectbox", "dataframe", "download_button", "rerun"):
            monkeypatch.setattr(app.st, name, getattr(self, name), raising=False)
        monkeypatch.setattr(app.st, "columns", lambda count: [nullcontext() for _ in range(count)],
                            raising=False)

    def button(self, label, **kwargs):
        key = kwargs.get("key")
        self.events.append(("button", label, key, kwargs))
        clicked = key in self.clicks and not kwargs.get("disabled", False)
        if clicked:
            self.clicks.remove(key)
            if callable(kwargs.get("on_click")):
                kwargs["on_click"](*kwargs.get("args", ()), **kwargs.get("kwargs", {}))
        return clicked

    def selectbox(self, label, options, **kwargs):
        key = kwargs["key"]
        value = self.selections.get(key, self.app.st.session_state.get(key, options[0]))
        assert value in options
        self.app.st.session_state[key] = value
        labels = [kwargs["format_func"](option) for option in options]
        self.events.append(("selectbox", label, list(options), labels, value))
        return value

    def dataframe(self, rows, **kwargs):
        self.tables.append((deepcopy(rows), deepcopy(kwargs)))

    def download_button(self, label, data, file_name, mime, **kwargs):
        assert isinstance(data, bytes)
        self.downloads.append((label, data, file_name, mime, kwargs))
        return False

    def rerun(self, **kwargs):
        self.reruns += 1
        raise RerunRequested()

    def text(self, kind):
        return "\n".join(item[1] for item in self.events if item[0] == kind)


class Recorder:
    def __init__(self, save_record=None):
        self.state = {"pending": 0, "failed": 0, "last_saved_date": "", "revision": 0}
        self.closed = False
        self.retries = 0

    def status(self):
        return deepcopy(self.state)

    def retry_failed(self):
        self.retries += 1
        count = self.state["failed"]
        self.state.update(pending=count, failed=0, revision=self.state["revision"] + 1)
        return count

    def close(self):
        self.closed = True


class Backend:
    def __init__(self):
        self.records = {
            "2026-12": [record(), record("2026-12-02", eligible=0, documented=0)],
            "2026-11": [record("2026-11-30")],
        }
        self.calls = []
        self.fail = ""

    def list_months(self):
        self.calls.append(("list",))
        if self.fail == "list":
            raise StorageError("PRIVATE_STORAGE_RESPONSE")
        return sorted(self.records, reverse=True)

    def load_month(self, month):
        self.calls.append(("load", month))
        if self.fail == "load":
            raise StorageError("PRIVATE_STORAGE_RESPONSE")
        return deepcopy(self.records.get(month, []))

    def upsert(self, value):
        raise AssertionError("Rendering a report must never write an audit.")


@pytest.fixture
def report_ui(app, monkeypatch):
    ui = AuditUI(app, monkeypatch)
    recorder = Recorder()
    backend = Backend()
    store = object()
    creations = []
    def backend_factory(value):
        assert value is store
        creations.append(value)
        return backend
    monkeypatch.setattr(app, "CapdAuditStore", backend_factory)
    monkeypatch.setattr(app, "session_capd_audit_recorder", lambda value: recorder)
    monkeypatch.setattr(app, "display_time", lambda: datetime(2026, 12, 3, 16, tzinfo=EASTERN))
    app.st.session_state.update(page="Patient Safety Check", capd_audit_recorder=recorder,
                                capd_audit_context="synthetic-storage-context")
    return SimpleNamespace(app=app, ui=ui, recorder=recorder, backend=backend,
                           store=store, creations=creations)


def test_audit_landing_has_named_button_and_no_history_read_until_clicked(report_ui):
    env = report_ui
    env.app.patient_safety_page(env.store)
    assert any(event[:3] == ("button", "CAPD Audit", "open_capd_audit")
               for event in env.ui.events)
    assert env.ui.text("title") == "Patient Safety Check"
    assert [event[1] for event in env.ui.events if event[0] == "button"] == [
        "CAPD Audit", "Foley Catheters", "CVC"]
    assert env.backend.calls == [] and env.creations == []
    assert env.ui.tables == []
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(env.store)
    assert env.backend.calls == [("list",), ("load", "2026-12")]
    assert env.app.st.session_state["capd_audit_open"] is True
    assert "One row per date" not in env.ui.text("caption")
    assert "Nursing documentation compliance =" not in env.ui.text("caption")
    assert "Physician order compliance =" not in env.ui.text("caption")


def test_report_has_date_first_requested_columns_and_matching_csv(report_ui):
    env = report_ui
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(env.store)
    rows, options = env.ui.tables[-1]
    assert list(rows[0]) == options["column_order"] == COLUMNS
    assert options["hide_index"] is True
    assert rows == [
        dict(zip(COLUMNS, ["12/02/2026", 10, 0, 0, "N/A", "N/A", "N/A", "N/A"])),
        dict(zip(COLUMNS, ["12/01/2026", 10, 10, 5, "50.0%", "N/A", "N/A", "N/A"])),
    ]
    label, payload, name, mime, _ = env.ui.downloads[-1]
    assert label == "Download CAPD audit (CSV)"
    assert name == "capd_audit_2026_12.csv" and mime == "text/csv"
    parsed = csv.DictReader(StringIO(payload.decode("utf-8")))
    assert parsed.fieldnames == COLUMNS
    csv_rows = list(parsed)
    assert [row["Nursing documentation compliance"] for row in csv_rows] == ["N/A", "50.0%"]
    assert "does not establish when an assessment was performed" not in env.ui.text("caption")


def test_current_report_displays_nursing_and_order_compliance_separately(report_ui):
    env = report_ui
    env.backend.records["2026-12"] = [dict(record(), order_evaluable=10, ordered=8)]
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(env.store)
    row = env.ui.tables[-1][0][0]
    assert row["CAPD documented"] == 5 and row["CAPD orders"] == 8
    assert row["Nursing documentation compliance"] == "50.0%"
    assert row["Physician order compliance"] == "80.0%"
    assert row["Orders assessed"] == 10


def test_month_selector_loads_only_the_requested_month(report_ui):
    env = report_ui
    env.ui.clicks.add("open_capd_audit")
    env.ui.selections["capd_audit_month"] = "2026-11"
    env.app.patient_safety_page(env.store)
    assert env.backend.calls == [("list",), ("load", "2026-11")]
    selector = next(item for item in env.ui.events if item[0] == "selectbox")
    assert selector[1] == "Reporting month"
    assert selector[3] == ["December 2026", "November 2026"]
    assert env.ui.tables[-1][0][0]["Date"] == "11/30/2026"
    assert env.ui.downloads[-1][2] == "capd_audit_2026_11.csv"


def test_report_cache_avoids_repeated_reads_and_refresh_reloads(report_ui):
    env = report_ui
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(env.store)
    env.backend.records["2026-12"][0]["documented"] = 8
    env.app.patient_safety_page(env.store)
    assert env.backend.calls == [("list",), ("load", "2026-12")]
    assert env.ui.tables[-1][0][1]["Nursing documentation compliance"] == "50.0%"
    env.ui.clicks.add("refresh_capd_audit")
    env.app.patient_safety_page(env.store)
    assert env.backend.calls == [("list",), ("load", "2026-12"),
                                  ("list",), ("load", "2026-12")]
    assert env.ui.tables[-1][0][1]["Nursing documentation compliance"] == "80.0%"


@pytest.mark.parametrize("failure", ["list", "load"])
def test_storage_errors_are_static_and_visible_without_claiming_an_empty_report(report_ui, failure):
    env = report_ui
    env.backend.fail = failure
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(env.store)
    assert "could not be loaded" in env.ui.text("error")
    assert "Refresh report" in env.ui.text("error")
    assert "PRIVATE_STORAGE_RESPONSE" not in str(env.ui.events)
    assert "No CAPD audits" not in env.ui.text("info")
    assert env.ui.tables == [] and env.ui.downloads == []


def test_session_only_mode_explicitly_has_no_audit_persistence(report_ui):
    env = report_ui
    env.ui.clicks.add("open_capd_audit")
    env.app.patient_safety_page(None)
    assert "Session-only test prints are not recorded" in env.ui.text("info")
    assert env.backend.calls == [] and env.creations == []
    assert env.ui.tables == [] and env.ui.downloads == []


@pytest.mark.parametrize("pending,failed,expected", [
    (1, 0, "pending"), (0, 1, "failed"), (0, 0, "saved"),
])
def test_save_status_distinguishes_pending_failed_and_confirmed(report_ui, pending, failed, expected):
    env = report_ui
    env.recorder.state.update(pending=pending, failed=failed,
                              last_saved_date="2026-12-01", revision=1)
    env.app.capd_audit_save_status()
    if expected == "pending":
        assert "Saving the CAPD audit" in env.ui.text("caption")
        assert "audit saved" not in env.ui.text("caption")
    elif expected == "failed":
        assert "has not been saved" in env.ui.text("warning")
        assert "audit saved" not in env.ui.text("caption")
    else:
        assert "CAPD audit saved for 12/01/2026" in env.ui.text("caption")
        assert not env.ui.text("warning")
    assert env.backend.calls == []


def test_capture_failure_has_an_explicit_full_list_retry_message(report_ui):
    env = report_ui
    event = Event()
    event.set()
    env.app.st.session_state["capd_audit_capture_failed"] = event
    env.app.capd_audit_save_status()
    assert "could not be recorded" in env.ui.text("warning")
    assert "Download the current full list again" in env.ui.text("warning")


def test_completed_revision_refreshes_audit_once_without_extending_session_activity(report_ui):
    env = report_ui
    ss = env.app.st.session_state
    ss.update(capd_audit_open=True, capd_audit_observed_revision=0,
              capd_audit_months=["2026-12"], capd_audit_report_cache={"old": "cache"})
    activity = ss["last_activity"]
    env.recorder.state.update(pending=1, revision=1)
    env.app.capd_audit_save_status()
    assert env.ui.reruns == 0 and "capd_audit_report_cache" in ss
    env.recorder.state.update(pending=0, last_saved_date="2026-12-01", revision=2)
    with pytest.raises(RerunRequested):
        env.app.capd_audit_save_status()
    assert env.ui.reruns == 1
    assert "capd_audit_months" not in ss and "capd_audit_report_cache" not in ss
    assert ss["capd_audit_observed_revision"] == 2
    assert ss["last_activity"] == activity
    env.app.capd_audit_save_status()
    assert env.ui.reruns == 1 and env.backend.calls == []
    env.app.patient_safety_page(env.store)
    assert env.backend.calls == [("list",), ("load", "2026-12")]


def test_completed_revision_does_not_rerun_the_print_workspace(report_ui):
    env = report_ui
    env.app.st.session_state.update(page="Print all", capd_audit_open=True,
                                    capd_audit_observed_revision=0)
    env.recorder.state.update(last_saved_date="2026-12-01", revision=2)
    env.app.capd_audit_save_status()
    assert env.ui.reruns == 0 and env.backend.calls == []


def test_retry_button_queues_failed_audits_without_writing_from_the_ui(report_ui):
    env = report_ui
    env.app.st.session_state["capd_audit_open"] = True
    env.recorder.state.update(failed=1, revision=1)
    env.ui.clicks.add("retry_capd_audit")
    env.app.patient_safety_page(env.store)
    assert env.recorder.retries == 1
    assert env.recorder.status()["pending"] == 1
    assert "Retry started" in env.ui.text("info")


def test_storage_context_change_closes_old_recorder_and_clears_history_caches(app, monkeypatch):
    backend = Backend()
    created = []
    def recorder_factory(save_record):
        result = Recorder(save_record)
        created.append(result)
        return result
    monkeypatch.setattr(app, "CapdAuditStore", lambda value: backend)
    monkeypatch.setattr(app, "CapdAuditRecorder", recorder_factory)
    first_store, second_store = object(), object()
    old = app.session_capd_audit_recorder(first_store)
    ss = app.st.session_state
    ss.update(capd_audit_months=["2026-12"], capd_audit_report_cache={"old": "cache"},
              capd_audit_observed_revision=5)
    assert app.session_capd_audit_recorder(first_store) is old
    assert "capd_audit_report_cache" in ss
    new = app.session_capd_audit_recorder(second_store)
    assert old.closed and new is not old and len(created) == 2
    assert all(key not in ss for key in ("capd_audit_months", "capd_audit_report_cache",
                                        "capd_audit_observed_revision"))
    assert backend.calls == []


def test_morning_policy_replaces_cached_afternoon_recorder(app, monkeypatch):
    backend = Backend()
    monkeypatch.setattr(app, "CapdAuditStore", lambda value: backend)
    monkeypatch.setattr(app, "CapdAuditRecorder", Recorder)
    store = object()
    old = Recorder()
    app.st.session_state.update(capd_audit_recorder=old, capd_audit_context=str(id(store)),
                                capd_audit_months=["2026-12"],
                                capd_audit_report_cache={"old": "cache"})
    current = app.session_capd_audit_recorder(store)
    assert current is not old and old.closed
    assert app.st.session_state["capd_audit_context"].startswith("morning:")
    assert "capd_audit_report_cache" not in app.st.session_state
    assert "capd_audit_months" not in app.st.session_state
    assert backend.calls == []
