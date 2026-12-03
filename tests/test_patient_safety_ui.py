"""Real Streamlit patient-safety controls with synthetic devices and no network."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
import requests
from streamlit.testing.v1 import AppTest

from models import new_sheet, new_vault


APP_PATH = Path(__file__).parents[1] / "app.py"
SOURCE = '''
import importlib.util
import time
from datetime import datetime
import streamlit as st
from lab_windows import EASTERN
from models import new_vault

spec = importlib.util.spec_from_file_location("patient_safety_native_app", __APP_PATH__)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

ss = st.session_state
ss.setdefault("vault", new_vault())
ss.setdefault("drafts", {})
ss.setdefault("backend_calls", [])
ss.setdefault("recorder_calls", 0)
ss.setdefault("authenticated", True)
ss.setdefault("login_at", time.monotonic())
ss.setdefault("last_activity", time.monotonic())
ss.setdefault("idle_seconds", 900)
ss["page"] = "Patient Safety Check"
ss["capd_audit_context"] = "synthetic-patient-safety"

class Recorder:
    def status(self):
        return {"pending": 0, "failed": 0, "last_saved_date": "", "revision": 0}

recorder = Recorder()
ss["capd_audit_recorder"] = recorder

def get_recorder(store):
    ss["recorder_calls"] += 1
    return recorder

class History:
    def __init__(self, store):
        ss["backend_calls"].append(("create",))

    def list_months(self):
        ss["backend_calls"].append(("list",))
        return []

    def load_month(self, month):
        ss["backend_calls"].append(("load", month))
        return []

    def upsert(self, record):
        raise AssertionError("Opening patient-safety lists must not write history.")

app.CapdAuditStore = History
app.session_capd_audit_recorder = get_recorder
app.display_time = lambda: datetime(2026, 12, 3, 14, tzinfo=EASTERN)
app.patient_safety_page(object())
'''.replace("__APP_PATH__", repr(str(APP_PATH)))


def device(kind, label, date="", **overrides):
    return {"id": uuid4().hex, "kind": kind, "label": label, "date": date,
            "size": "", "secured": "", "status": "", "removed": False,
            "include": True, **overrides}


def handoff(room, *devices):
    sheet = new_sheet(room)
    sheet["fields"]["Diagnoses"] = "Synthetic device review"
    sheet["devices"] = {"rows": list(devices), "notes": []}
    return sheet


def default_rooms():
    # Intentionally inserted out of room order. December 3 is Day 10 for
    # November 24 and Day 9 for November 25 under the existing convention.
    return {
        "P4106": handoff("P4106", device("CVC", "CVC Left femoral")),
        "P4104": handoff("P4104", device("PICC", "PICC Right arm", "11/24/2026")),
        "P4102": handoff("P4102", device("Urinary catheter", "Foley 8 Fr"),
                         device("CVC", "CVC Right IJ", "11/25/2026")),
    }


@pytest.fixture
def safety_ui(monkeypatch):
    def blocked_request(*args, **kwargs):
        raise AssertionError("Synthetic patient-safety UI tests must not make HTTP requests.")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked_request)
    at = AppTest.from_string(SOURCE, default_timeout=15)
    vault = new_vault()
    vault["rooms"] = default_rooms()
    at.session_state["vault"] = vault
    at.session_state["drafts"] = {}
    at.run()
    assert not at.exception
    return at


def click(at, key):
    at.button(key=key).click().run()
    assert not at.exception, [item.value for item in at.exception]
    assert not at.error, [item.value for item in at.error]
    for button_key in ("open_capd_audit", "open_foley_check", "open_cvc_check"):
        assert at.button(key=button_key).proto.type == ("primary" if button_key == key else "secondary")


def table_rows(at):
    assert len(at.dataframe) == 1
    return at.dataframe[0].value.to_dict("records")


def test_landing_has_three_buttons_in_separate_columns_and_no_history_read(safety_ui):
    at = safety_ui
    assert [item.value for item in at.title] == ["Patient Safety Check"]
    assert [item.label for item in at.button] == ["CAPD Audit", "Foley Catheters", "CVC"]
    columns = at.get("column")
    assert len(columns) == 3
    assert [[button.label for button in column.get("button")] for column in columns] == [
        ["CAPD Audit"], ["Foley Catheters"], ["CVC"],
    ]
    assert not at.dataframe
    assert not at.caption
    assert at.session_state["backend_calls"] == []
    assert at.session_state["recorder_calls"] == 0


def test_foley_button_shows_only_current_foley_rooms_without_storage(safety_ui):
    at = safety_ui
    before = deepcopy(at.session_state["vault"])
    click(at, "open_foley_check")
    assert [item.value for item in at.subheader] == ["Foley Catheters"]
    assert table_rows(at) == [{"Room": "P4102"}]
    assert "1 patient" in [item.value for item in at.caption]
    assert at.session_state["patient_safety_view"] == "foley"
    assert at.session_state["capd_audit_open"] is False
    assert at.session_state["backend_calls"] == []
    assert at.session_state["recorder_calls"] == 0
    assert at.session_state["vault"] == before


def test_cvc_table_shows_day_threshold_and_unknown_dates(safety_ui):
    at = safety_ui
    before = deepcopy(at.session_state["vault"])
    click(at, "open_cvc_check")
    assert [item.value for item in at.subheader] == ["Central Venous Catheters"]
    assert table_rows(at) == [
        {"Room": "P4102", "Line": "CVC Right IJ", "Days": "9", "Alert": ""},
        {"Room": "P4104", "Line": "PICC Right arm", "Days": "10", "Alert": "!"},
        {"Room": "P4106", "Line": "CVC Left femoral", "Days": "Unknown", "Alert": ""},
    ]
    assert "3 patients" in [item.value for item in at.caption]
    assert "! = 10 days or more. PICCs are included." in [item.value for item in at.caption]
    assert at.session_state["backend_calls"] == []
    assert at.session_state["recorder_calls"] == 0
    assert at.session_state["vault"] == before


def test_current_drafts_override_saved_devices_and_draft_only_room_is_visible(safety_ui):
    at = safety_ui
    saved = deepcopy(at.session_state["vault"])
    current = deepcopy(saved["rooms"]["P4102"])
    current["devices"]["rows"] = [device("CVC", "CVC New draft line", "12/03/2026")]
    drafts = {
        "P4102": current,
        "P4108": handoff("P4108", device("Urinary catheter", "Foley new draft")),
    }
    at.session_state["drafts"] = deepcopy(drafts)
    click(at, "open_foley_check")
    assert table_rows(at) == [{"Room": "P4108"}]
    click(at, "open_cvc_check")
    assert table_rows(at)[0] == {
        "Room": "P4102", "Line": "CVC New draft line", "Days": "1", "Alert": "",
    }
    assert not any(row["Line"] == "CVC Right IJ" for row in table_rows(at))
    assert at.session_state["vault"] == saved
    assert at.session_state["drafts"] == drafts
    assert at.session_state["backend_calls"] == []


def test_switching_from_capd_to_device_views_does_not_read_history(safety_ui):
    at = safety_ui
    click(at, "open_capd_audit")
    assert [item.value for item in at.subheader] == ["CAPD Audit"]
    assert at.session_state["backend_calls"] == [("create",), ("list",), ("load", "2026-12")]
    assert at.session_state["recorder_calls"] == 1
    assert at.session_state["capd_audit_open"] is True
    initial_calls = deepcopy(at.session_state["backend_calls"])
    click(at, "open_cvc_check")
    assert table_rows(at)[1]["Alert"] == "!"
    at.run()
    assert not at.exception
    click(at, "open_foley_check")
    assert table_rows(at) == [{"Room": "P4102"}]
    assert at.session_state["backend_calls"] == initial_calls
    assert at.session_state["recorder_calls"] == 1
    assert at.session_state["capd_audit_open"] is False
    assert not at.selectbox
    click(at, "open_capd_audit")
    assert at.session_state["backend_calls"] == initial_calls + [("create",), ("list",), ("load", "2026-12")]
    assert at.session_state["recorder_calls"] == 2
    assert not at.dataframe


@pytest.mark.parametrize("key,expected", [
    ("open_foley_check", "No Foley catheters are listed in the current handoffs."),
    ("open_cvc_check", "No central venous catheters are listed in the current handoffs."),
])
def test_current_rooms_without_matching_devices_get_an_empty_list_message(safety_ui, key, expected):
    at = safety_ui
    vault = deepcopy(at.session_state["vault"])
    vault["rooms"] = {"P4102": handoff("P4102")}
    at.session_state["vault"] = vault
    click(at, key)
    assert not at.dataframe
    assert expected in [item.value for item in at.info]
    assert at.session_state["backend_calls"] == []


def test_absent_census_and_hidden_device_data_are_distinguished(safety_ui):
    at = safety_ui
    vault = deepcopy(at.session_state["vault"])
    vault["rooms"] = {}
    at.session_state["vault"] = vault
    click(at, "open_cvc_check")
    assert [item.value for item in at.info] == ["No current handoffs."]
    hidden = handoff("P4102", device("CVC", "CVC Hidden", "11/24/2026"))
    hidden["import_warnings"] = {"u": [{"action": "devices_hidden"}]}
    vault["rooms"] = {"P4102": hidden}
    at.session_state["vault"] = vault
    at.run()
    assert not at.exception
    assert not at.dataframe
    assert "Device data needs review: P4102." in [item.value for item in at.caption]
    assert at.session_state["backend_calls"] == []
