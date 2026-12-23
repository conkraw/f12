"""Synthetic checks for the current set PEEP on the PICU Face Page."""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from exports import handoffs_html, handoffs_pdf
from face_page_utility import PREVIEW_KEY, create_face_page, preview_matches
from importing import import_replacement
from models import new_sheet, new_vault, validate_sheet
from safety_cover import COVER_COLUMNS, safety_cover_rows
from safety_cover_render import (_COL_WIDTHS, _MARGIN, _WIDTH, safety_cover_html,
                                 safety_cover_pdf)


def support(mode, value="", room="P4101"):
    sheet = new_sheet(room)
    values = {"FiO2 set (%)": "35 %"}
    if value:
        values["PEEP (cm H2O)"] = value
    sheet["ventilation"] = {"mode": mode, "values": values}
    validate_sheet(sheet)
    return sheet


def row(sheet):
    before = deepcopy(sheet)
    result = safety_cover_rows([sheet])[0]
    assert before == sheet
    return result


@pytest.mark.parametrize("mode, family", [
    ("PRVC", "PRVC"), ("SIMV/PRVC + PS", "PRVC"), ("PRVC-IMV", "PRVC"),
    ("Volume Targeted Pressure Control - PS", "PRVC"),
    ("Volume Targeted Pressure Control - Continuous Mandatory Ventilation", "PRVC"),
    ("VC", "VC"), ("VCV", "VC"), ("VC-CMV", "VC"), ("VC-IMV", "VC"),
    ("Volume Control - Intermittent Mandatory Ventilation", "VC"),
    ("PC", "PC"), ("PCV", "PC"), ("PC-IMV", "PC"), ("PC-CMV", "PC"),
    ("Pressure Control - Continuous Mandatory Ventilation", "PC"),
])
def test_import_current_main_peep_only(mode, family):
    source = f"""cccccccc
Invasive Ventilation:
Mode: Vent Mode: {mode}
Set PEEP: PEEP (cm H2O): (S) 8 cm H2O
FiO2: FiO2 set (%): 35 %
NAVA Ventilator Settings:
NAVA level: 2
Set PEEP: 9
CPAP Trial Settings:
Pressure Support: 12
Set PEEP: 6
All Vent Modes:
cccccccc"""
    result = import_replacement("P4101", source, new_vault()["settings"])
    assert not result.errors and result.sheet
    actual = row(result.sheet)
    assert (actual["respiratory_support"], actual["peep"], actual["fio2"]) == (family, "8", "35%")


@pytest.mark.parametrize("value, expected", [
    ("0", "0"), ("(S) 6.50 cm H₂O", "6.5"), ("12 cmH20", "12"),
    ("", "-"), ("No data recorded", "-"), ("6-12", "?"),
    ("6 to 10", "?"), ("-4", "?"), ("3 L/min", "?"),
])
def test_set_peep_read_as_one_pressure(value, expected):
    assert row(support("PRVC", value))["peep"] == expected


@pytest.mark.parametrize("mode", ["HFOV", "APRV", "PS-CPAP", "NAVA", "VSV", "SIMV"])
def test_other_modes_do_not_populate_the_column(mode):
    assert row(support(mode, "9"))["peep"] == "-"


def test_niv_heliox_and_missing_support():
    sheet = new_sheet("P4102")
    assert row(sheet)["peep"] == "-"
    sheet["heliox_percent"] = "80/20"
    sheet["noninvasive"] = [{"device": "BiPAP", "values": {"IPAP": "15", "EPAP": "7"},
                             "flow_inferred": False, "pressure_inferred": False}]
    actual = row(sheet)
    assert actual["respiratory_support"] == "BIPAP 15/7\nHeliox 80/20"
    assert actual["peep"] == "-"


@pytest.mark.parametrize("mode, earlier, current, expected", [
    ("PC", "PRVC", "", "-"), ("VC", "PS-CPAP", "7", "7"), ("PS-CPAP", "PRVC", "5", "-"),
])
def test_never_fall_back_to_an_included_prior_mode(mode, earlier, current, expected):
    sheet = support(mode, current)
    sheet["ventilation"]["mode_history"] = {
        "latest_confirmed": True, "reported_at": "2026-12-02T15:00", "notes": [],
        "other_modes": [{"mode": earlier, "values": {"PEEP (cm H2O)": "14"},
                         "include": True, "reported_at": "2026-12-02T10:00"}]}
    validate_sheet(sheet)
    assert row(sheet)["peep"] == expected
    sheet["ventilation"]["mode_history"]["latest_confirmed"] = False
    assert row(sheet)["peep"] == "?"


def test_failed_or_off_snapshot_cannot_supply_a_previous_pressure():
    sheet = support("PRVC", "9")
    for warning in ("c", "d", "cd"):
        sheet["import_warnings"] = {warning: [{"action": "not_updated"}]}
        assert row(sheet)["peep"] == "?"
    sheet["import_warnings"] = {"e": [{"action": "not_updated"}]}
    assert row(sheet)["peep"] == "9"
    sheet["sbs_vent_mode"] = ""
    assert row(sheet)["peep"] == "?"


def test_layout_standalone_and_combined_print():
    assert len(_COL_WIDTHS) == len(COVER_COLUMNS) == 16
    assert sum(_COL_WIDTHS) == _WIDTH - 2 * _MARGIN
    sheets = [support("PRVC", "7.5"), support("VC", "11", "P4102"), support("PC", "9", "P4103")]
    for html in (safety_cover_html(sheets), handoffs_html(sheets)):
        assert html.index('>Resp support</th>') < html.index('>PEEP</th>') < html.index('>FiO2</th>')
        for value in ("7.5", "11", "9"):
            assert html.count(f'<td class="face-peep">{value}</td>') == 1
    for pdf in (safety_cover_pdf(sheets), handoffs_pdf(sheets)):
        text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
        assert text.index("Resp support") < text.index("PEEP") < text.index("FiO2")
        for value in ("7.5", "11", "9"):
            assert value in text.split()


def test_preview_refresh_after_pressure_edit():
    sheet = support("PRVC", "6")
    rooms, state = {sheet["room"]: sheet}, {}
    assert create_face_page(state, rooms, authorize=lambda: True)
    assert '<td class="face-peep">6</td>' in state[PREVIEW_KEY]["html"]
    sheet["ventilation"]["values"]["PEEP (cm H2O)"] = "8"
    assert not preview_matches(state[PREVIEW_KEY], rooms)
    assert create_face_page(state, rooms, authorize=lambda: True)
    assert '<td class="face-peep">8</td>' in state[PREVIEW_KEY]["html"]


def test_large_census_keeps_column_on_every_page():
    sheets = [support("PC", "8", f"P{4100+i}") for i in range(65)]
    pages = PdfReader(BytesIO(safety_cover_pdf(sheets))).pages
    assert len(pages) > 1
    rows = []
    for page in pages:
        text = page.extract_text()
        assert "PEEP" in text.splitlines() or "PEEP" in text.split()
        rows.extend(text.split())
    assert all(rows.count(sheet["room"]) == 1 for sheet in sheets)
