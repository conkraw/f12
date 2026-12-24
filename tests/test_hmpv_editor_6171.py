"""Synthetic regressions for visible HMPV labels and unchanged Epic data."""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement
from labs import display_component
from models import new_vault
from test_callbacks import app, open_room
from test_ui_smoke import equip


def imported(status="Detected (A)", general_lab=False):
    header, divider = ("LABS:", "gggggggg") if general_lab else ("Respiratory Viral Panel:", "oooooooo")
    source = (f"{divider}\n{header}\nComponent\tValue\tDate\n"
              f"\tHUMMETARNA\t{status}\t12/01/2026\n{divider}")
    result = import_replacement("P4102", source, new_vault()["settings"])
    assert not result.errors
    return result.sheet


@pytest.mark.parametrize("old_name", ["HUMMETARNA", "Human metapneumovirus", "hMPV", "HMPV"])
@pytest.mark.parametrize("status", ["Detected (A)", "Not Detected", "Pending"])
def test_editor_hmpv_and_stored_source_unchanged(app, monkeypatch, old_name, status):
    open_room(app)
    sheet = imported(status)
    row = sheet["viral_panel"]["rows"][0]
    row["name"] = old_name
    before = deepcopy(sheet["viral_panel"])
    app.set_editor("P4102", sheet)
    equip(app, monkeypatch)
    visible = []
    app.st.text = visible.append
    app.st.markdown = lambda markup, **kwargs: visible.append(markup)
    key = "viral_" + row["id"] + "_name"
    if status == "Pending":
        app.st.session_state[key] = "HUMMETARNA"
    app.viral_editor(app.st.session_state["drafts"]["P4102"])
    assert "HMPV | " + status + " | 12/01/2026" in visible
    assert "HUMMETARNA" not in " ".join(visible)
    assert app.st.session_state[key] == "HMPV"
    assert app.editor_snapshot("P4102")["viral_panel"] == before
    assert any("Rapid Viral Panel:" in line for line in visible) == (status == "Detected (A)")


def test_user_label_and_exclusion_still_work(app, monkeypatch):
    open_room(app)
    sheet = imported()
    row = sheet["viral_panel"]["rows"][0]
    row["name"] = "Custom label"
    app.set_editor("P4102", sheet)
    equip(app, monkeypatch)
    state = app.st.session_state
    app.viral_editor(state["drafts"]["P4102"])
    key = "viral_" + row["id"] + "_"
    assert state[key + "name"] == "Custom label"
    state[key + "name"] = "Edited"
    app.viral_row_change("P4102", row["id"], "name", key + "name")
    state[key + "include"] = False
    app.viral_row_change("P4102", row["id"], "include", key + "include")
    edited = app.editor_snapshot("P4102")["viral_panel"]["rows"][0]
    assert edited["component"] == "HUMMETARNA"
    assert edited["name"] == "Edited" and edited["include"] is False


def test_general_labs_and_printed_results(app, monkeypatch):
    open_room(app)
    sheet = imported(general_lab=True)
    app.set_editor("P4102", sheet)
    equip(app, monkeypatch)
    visible = []
    app.st.text = visible.append
    app.labs_vitals_editor(app.st.session_state["drafts"]["P4102"])
    assert "HMPV | Detected (A) | 12/01/2026" in visible
    assert sheet["labs"]["rows"][0]["component"] == "HUMMETARNA"
    pdf = PdfReader(BytesIO(handoff_pdf(sheet)))
    for text in [handoff_text(sheet), handoff_html(sheet), pdf.pages[0].extract_text()]:
        assert "HMPV" in text and "HUMMETARNA" not in text


@pytest.mark.parametrize("code", ["HUMRHINENRNA", "HUMMETARNA_OTHER", "RESPSYNVRNA"])
def test_unrelated_components_stay_unchanged(app, code):
    assert app._review_component(code) == code
    assert display_component(code) == code
