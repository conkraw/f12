"""Synthetic Epic respiratory samples for PICU Handoff v6.168."""
from io import BytesIO
import json

import pytest
from pypdf import PdfReader

from batching import available_handoffs
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf
from face_page_respiratory import face_respiratory
from heliox import parse_heliox
from importing import import_replacement, import_sections
from models import (new_sheet, new_vault, respiratory_text, save_sheet_in,
                    validate_sheet, ValidationError)
from security import generate_key, open_vault, seal_vault
from test_callbacks import app


GAS = """Supplemental Gases:
Supplemental Gases
Supplemental Gases: Heliox
Heliox Percent: 80/20
Heliox Tank Pressure (psi): 1375 psi
Heliox Flow Rate (L/min): 4 L/min
FiO2 set (%): 25 %
Heliox actual flow (L/min): (!) 7
Heliox witness: Synthetic Witness
FiO2 (%): 25 %"""
HFNC = """dddddddd
Non-invasive Ventilation:
O2 Delivery Method: High flow nasal cannula
FiO2 (%): 25 %
O2 Flow Rate (L/min): 11 L/min
dddddddd
"""


def c_block(content):
    return "cccccccc\nInvasive Ventilation:\n" + content + "\ncccccccc\n"


def fresh(source, room="P4102"):
    result = import_replacement(room, source, new_vault()["settings"])
    assert not result.errors and result.sheet
    validate_sheet(result.sheet)
    return result.sheet


@pytest.mark.parametrize("source, expected", [
    (GAS, "80/20"),
    ("Supplemental Gases: Heliox\nHeliox Percent: 70/30", "70/30"),
    ("Supplemental Gases: Supplemental Gases: Heliox\nHeliox Percent:\n60 / 40", "60/40"),
    ("Supplemental Gases\nHeliox\nHeliox Percent\t(S) 80% / 20%", "80/20"),
    ("SUPPLEMENTAL GASES\tHELIOX\r\nHeliox Percent： 80/20", "80/20"),
    (GAS + "\nHeliox Percent: 80 / 20", "80/20"),
    (GAS + "\nHeliox Percent: 70/30", ""),
    ("Supplemental Gases: Heliox", ""),
    ("Supplemental Gases: Heliox\nHeliox Percent: 80/30", ""),
    ("Supplemental Gases: Heliox\nHeliox Percent: unknown\nFiO2 (%): 30 %", ""),
    ("Supplemental Gases: Heliox\nCPAP Trial Settings:\nHeliox Percent: 70/30", ""),
    (None, None),
    ("Heliox Percent: 80/20", None),
    ("Supplemental Gases:\nHeliox Percent: 80/20", None),
    ("Supplemental Gases: Off\nHeliox Percent: 80/20", None),
    ("Supplemental Gases: Nitric Oxide\nHeliox Percent: 80/20", None),
    ("Supplemental Gases: Heliox discontinued\nHeliox Percent: 80/20", None),
    (GAS + "\nSupplemental Gases: None", None),
    (GAS + "\nHeliox Status: Off", None),
    ("Heliox Tank Pressure (psi): 999 psi\nHeliox Flow Rate (L/min): 4 L/min", None),
])
def test_selection_and_mixture(source, expected):
    assert parse_heliox(source) == expected


def test_hfnc_handoff_and_face_page():
    sheet = fresh(c_block("Mode:  \nAll Vent Modes:\n\n" + GAS) + HFNC)
    expected = "HFNC | Flow: 11 L/min | FiO2: 25 %\nHeliox 80/20"
    assert respiratory_text(sheet) == expected
    assert face_respiratory(sheet) == {"respiratory_support": "HFNC 11L\nHeliox 80/20", "fio2": "25%"}
    assert "Synthetic Witness" not in json.dumps(sheet)
    packet = PdfReader(BytesIO(handoffs_pdf([sheet])))
    assert len(packet.pages) == 2
    for text in [handoff_text(sheet), handoff_html(sheet),
                 PdfReader(BytesIO(handoff_pdf(sheet))).pages[0].extract_text(),
                 *[p.extract_text() for p in packet.pages]]:
        assert text.count("Heliox") == text.count("Heliox 80/20") == 1
        for other in ["Synthetic Witness", "1375 psi", "4 L/min", "actual flow", "Tank Pressure"]:
            assert other not in text


def test_ventilation_and_mixture_are_independent():
    sheet = fresh(c_block("Vent Mode: PRVC\nResp Rate (Set): 16\nPEEP (cm H2O): 5\n" + GAS))
    output = respiratory_text(sheet)
    assert "PRVC" in output and "Set RR: 16" in output
    assert output.splitlines()[-1] == "Heliox 80/20"


def test_no_assumed_mixture_or_fio2():
    result = import_replacement("P4102", c_block("Supplemental Gases: Heliox\nHeliox Percent: ?"),
                                new_vault()["settings"])
    assert not result.errors
    assert respiratory_text(result.sheet) == "Heliox"
    assert face_respiratory(result.sheet) == {"respiratory_support": "Heliox", "fio2": "-"}
    assert any("Heliox Percent" in message for message in result.notices)
    assert list(available_handoffs(new_vault(), {"P4102": result.sheet})) == ["P4102"]


def test_new_respiratory_import_clears_heliox():
    settings = new_vault()["settings"]
    original = fresh(c_block(GAS))
    for entry in [HFNC, c_block("Supplemental Gases: Off\nHeliox Percent: 80/20"),
                  c_block("Supplemental Gases:\nHeliox Flow Rate (L/min): 4 L/min")]:
        result = import_sections(original, entry, settings)
        assert not result.errors
        assert "heliox_percent" not in result.sheet
        assert "Heliox" not in respiratory_text(result.sheet)
    failed = import_sections(original, c_block("Vent Mode: PRVC\nVent Mode: CPAP"), settings)
    assert "cd" in failed.skipped and "heliox_percent" not in failed.sheet
    assert respiratory_text(original) == "Heliox 80/20"


def test_nitric_oxide_unchanged():
    sheet = fresh(c_block("Supplemental Gases: Nitric Oxide\n"
                          "Parts per Million Nitric Oxide Set: 15 ppm\nHeliox Percent: 80/20"))
    assert "NO @ 15 ppm" in respiratory_text(sheet)
    assert "heliox_percent" not in sheet
    assert "nitric_oxide_ppm" not in fresh(c_block(GAS))


def test_archived_rooms_and_heliox_only_batch_selection():
    active = fresh(c_block(GAS))
    other = fresh(HFNC, "P4104")
    vault = save_sheet_in(save_sheet_in(new_vault(), active), other)
    key = generate_key()
    restored = open_vault(seal_vault(vault, key), key)
    rooms = available_handoffs(restored, {})
    assert respiratory_text(rooms["P4102"]) == "Heliox 80/20"
    assert "Heliox" not in handoff_text(rooms["P4104"])
    assert "heliox_percent" not in new_sheet("P4106")


@pytest.mark.parametrize("bad", [None, 80, "80/30", "80 / 20", "80/20\nother", "0/100", "text"])
def test_reject_invalid_stored_values(bad):
    sheet = new_sheet("P4102")
    sheet["heliox_percent"] = bad
    with pytest.raises(ValidationError):
        validate_sheet(sheet)


def test_editor_and_new_paste(app, monkeypatch):
    from test_callbacks import open_room
    from test_ui_smoke import equip

    open_room(app)
    state = app.st.session_state
    state["paste"] = c_block(GAS) + HFNC
    app.create_handoff()
    sheet = state["drafts"]["P4102"]
    assert sheet == state["vault"]["rooms"]["P4102"]
    assert sheet["heliox_percent"] == "80/20"
    equip(app, monkeypatch)
    labels, buttons = [], {}
    monkeypatch.setattr(app.st, "text", labels.append)
    monkeypatch.setattr(app.st, "button", lambda title, **options: buttons.update({title: options}))
    app.ventilation_editor(sheet)
    assert "Heliox 80/20" in labels
    remove = buttons["Remove Heliox from handoff"]
    remove["on_click"](*remove["args"])
    assert "Heliox" not in respiratory_text(app.editor_snapshot("P4102"))
    assert "HFNC" in respiratory_text(app.editor_snapshot("P4102"))
    state["paste"] = c_block(GAS.replace("80/20", "70/30"))
    app.create_handoff()
    remove["on_click"](*remove["args"])
    assert respiratory_text(state["drafts"]["P4102"]) == "Heliox 70/30"
    state["paste"] = HFNC
    app.create_handoff()
    assert "Heliox" not in respiratory_text(state["vault"]["rooms"]["P4102"])


