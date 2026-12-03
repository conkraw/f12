"""Native Streamlit navigation and print controls using synthetic handoffs."""
from copy import deepcopy
from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from models import new_sheet, new_vault, save_sheet_in
from print_feedback import PREPARATION_KEY


APP_PATH = Path(__file__).parents[1] / "app.py"
SOURCE = '''
import importlib.util
import time
import streamlit as st

spec = importlib.util.spec_from_file_location("direct_print_native_app", __APP_PATH__)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

ss = st.session_state
ss.setdefault("authenticated", True)
ss.setdefault("login_at", time.monotonic())
ss.setdefault("last_activity", time.monotonic())
ss.setdefault("idle_seconds", 900)
ss.setdefault("page", "Handoff")
ss.setdefault("drafts", {})
ss.setdefault("base_sheets", {})
page = st.radio("Workspace", ["Handoff", "Print all"], key="page",
                on_change=app.workspace_changed, args=(None,))
ss["active_workspace"] = page
if page == "Print all":
    app.print_all_page(None)
else:
    app.handoff_page(None)
'''.replace("__APP_PATH__", repr(str(APP_PATH)))


@pytest.fixture
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Native print workflow tests must not make HTTP requests.")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


def native(page, *, edit=False):
    vault = new_vault()
    for room in ("P4102", "P4104"):
        sheet = new_sheet(room)
        sheet["fields"]["Diagnoses"] = "Synthetic native print " + room
        vault = save_sheet_in(vault, sheet)
    at = AppTest.from_string(SOURCE, default_timeout=20)
    at.session_state["vault"] = vault
    at.session_state["vault_sha"] = None
    at.session_state["page"] = page
    at.session_state["drafts"] = deepcopy(vault["rooms"]) if edit else {}
    at.session_state["base_sheets"] = deepcopy(vault["rooms"]) if edit else {}
    if edit:
        at.session_state["current_room"] = "P4102"
        at.session_state["room_choice"] = "P4102"
        at.session_state["handoff_tab"] = "Edit handoff"
        at.session_state["handoff_active_tab"] = "Edit handoff"
        at.session_state["drafts"]["P4104"]["fields"]["Respiratory"] = "Native second room edit"
    at.run()
    assert not at.exception, [item.value for item in at.exception]
    return at


def download_control(at):
    downloads = at.get("download_button")
    assert len(downloads) == 1
    assert downloads[0].proto.label == "Print saved handoffs (PDF)"
    assert not downloads[0].proto.disabled
    return downloads[0]


def test_native_cold_print_page_has_enabled_direct_pdf_without_preparing(no_network):
    at = native("Print all")
    download_control(at)
    assert not at.error
    assert PREPARATION_KEY not in at.session_state
    assert at.session_state["handoff_pdf_cache"].stats["builds"] == 0
    at.multiselect(key="print_rooms").set_value(["P4104"]).run()
    assert not at.exception and not at.error
    download_control(at)
    assert PREPARATION_KEY not in at.session_state
    assert at.session_state["handoff_pdf_cache"].stats["builds"] == 0


def test_native_save_button_preserves_pending_edit_and_navigates_to_prepared_print_page(no_network):
    at = native("Handoff", edit=True)
    sheet_id = at.session_state["drafts"]["P4102"]["id"]
    from models import SYSTEMS
    key = "field_" + sheet_id + "_" + str(SYSTEMS.index("Neurologic"))
    at.text_area(key=key).set_value("Native pending field edit")
    at.button(key="save_and_go_to_print").click().run()
    assert not at.exception, [item.value for item in at.exception]
    assert not at.error, [item.value for item in at.error]
    assert at.radio(key="page").value == "Print all"
    assert at.session_state["vault"]["rooms"]["P4102"]["fields"]["Neurologic"] == "Native pending field edit"
    assert at.session_state["vault"]["rooms"]["P4104"]["fields"]["Respiratory"] == "Native second room edit"
    assert at.session_state[PREPARATION_KEY]["count"] == 2
    assert "print_prepare_on_open" not in at.session_state
    download_control(at)
