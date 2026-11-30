"""Dated Epic SBS tables, 48-hour eligibility, and output regressions.

Every source fragment in this module is synthetic.
"""
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from pypdf import PdfReader

from exports import (handoff_html, handoff_pdf, handoff_text, handoffs_pdf,
                     pdf_content_signature)
from importing import import_sections
from lab_windows import EASTERN, display_clock
from models import automatic_vitals, new_sheet, new_vault, validate_sheet
from pdf_cache import SessionPdfCache, cached_handoffs_pdf
from sbs import parse_sbs, recognized_vent_mode, sbs_display_rows
from style_assert_helpers import without_style_tags


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=EASTERN)
NIV = "Bilevel Non Invasive Ventilation"
PC = "Pressure Control - Intermittent Mandatory Ventilation"


def block(key, body):
    return key * 24 + "\n" + body + "\n" + key * 24


def stamp(when):
    return when.strftime("%m/%d/%y %H%M")


def table(dates, values, label="Target Arousal Level (SBS)"):
    return "\t" + "\t".join(dates) + "\nOther\n" + label + "\t" + "\t".join(values)


def dated_source(when, value="-1", label="Target Arousal Level (SBS)"):
    return "Target Arousal Level:\n" + table([stamp(when)], ["SBS " + value], label)


def imported(source, mode="", *, history="", monitoring=False, room="P4102"):
    parts = [block("k", source), block("c", "Invasive Ventilation:\nMode: Vent Mode: " + mode + history)]
    if mode == NIV or not mode:
        parts.append(block("d", "Non-invasive Ventilation:\n"
                           "O2 Delivery Method: High flow nasal cannula\n"
                           "O2 Flow Rate (L/min): 12 L/min\nFiO2 (%): 35 %\n"
                           + ("Total Inspiratory Pressure (cm H2O): 14 cmH20\n"
                              "Expiratory Positive Airway Pressure (EPAP) (cmH20): 7 cmH20" if mode == NIV else "")))
    parts.append(block("u", "Endotracheal Tube:\n[REMOVED] ETT 5 mm-Secured at (cm): 16 cm"))
    if monitoring:
        parts.extend([block("l", "WAT Score:\nWAT-1 total score (0-12): 3"), block("y", "CAPD: 11")])
    with display_clock(NOW):
        result = import_sections(new_sheet(room), "\n".join(parts), new_vault()["settings"])
    assert not result.errors, result.errors
    validate_sheet(result.sheet)
    return result.sheet


def rendered(sheet, at=NOW):
    rows = sbs_display_rows(sheet, at)
    return "\n".join(row["label"] + ": " + row["value"] for row in rows)


def pdf_text(data):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)


@pytest.mark.parametrize("value", ["-1", "0"])
def test_bilevel_flow_history_never_allows_old_sbs_and_keeps_other_monitoring(value):
    history = "\nAll Vent Modes:\n\t12/10/26 0600\t12/10/26 1000\nOther\nVent Mode\tBiLevel NIV\tBiLevel NIV"
    sheet = imported(dated_source(NOW - timedelta(days=5), value), NIV,
                     history=history, monitoring=True)
    before = deepcopy(sheet)
    assert not recognized_vent_mode(sheet)
    with display_clock(NOW):
        outputs = [handoff_text(sheet, NOW), without_style_tags(handoff_html(sheet, NOW)),
                   pdf_text(handoff_pdf(sheet, NOW)), pdf_text(handoffs_pdf([sheet], NOW))]
    for output in outputs:
        assert "SBS: None" in output
        assert "SBS target:" not in output
        assert "WAT-1 total score (0-12): 3" in output
        assert "Neurobehavioral Monitoring" in output and "CAPD: 11" in output
        assert "BiPAP" in output and "HFNC" in output
    assert sheet == before


@pytest.mark.parametrize("mode", ["", NIV, "BiPAP", "CPAP NIV", "NAVA NIV", "AVAPS NIV", "Bubble CPAP"])
@pytest.mark.parametrize("age_hours, eligible", [(47.99, True), (48, True), (48.01, False)])
def test_recent_dated_zero_needs_no_invasive_support_and_cutoff_is_inclusive(mode, age_hours, eligible):
    when = NOW - timedelta(hours=age_hours)
    sheet = imported(dated_source(when, "0"), mode)
    expected = "SBS target: 0 [" + when.strftime("%m/%d/%Y %H:%M") + "]"
    assert rendered(sheet) == (expected if eligible else "SBS: None")


@pytest.mark.parametrize("mode", ["PRVC", PC, "NAVA", "AVAPS", "VC-CMV"])
def test_old_source_dated_target_zero_remains_eligible_with_invasive_mode(mode):
    sheet = imported(dated_source(NOW - timedelta(days=6), "0"), mode)
    assert recognized_vent_mode(sheet)
    assert rendered(sheet) == "SBS target: 0 [12/04/2026 12:00]"


def test_latest_dated_value_wins_across_multiple_columns_and_repeated_tables():
    source = "Target Arousal Level:\n" + table(
        ["12/08/26 0800", "12/09/26 0900", "12/10/26 1000"], ["SBS -2", "", "SBS 0"])
    source += "\n" + table(["12/10/26 1100", "12/07/26 1200"], ["SBS -1", "SBS 1"])
    sheet = imported(source)
    assert rendered(sheet) == "SBS target: -1 [12/10/2026 11:00]"


def test_empty_date_column_with_empty_value_does_not_shift_next_value():
    source = table(["", "12/09/26 0904"], ["", "SBS 0"])
    assert rendered(imported(source)) == "SBS target: 0 [12/09/2026 09:04]"


@pytest.mark.parametrize("source", [
    table(["", "12/09/26 0904"], ["SBS -1", "SBS 0"]),
    table(["12/09/26 0904", "12/09/26 0904"], ["SBS -1", "SBS 0"]),
    table(["12/09/26 0904"], ["SBS -1", "SBS 0"]),
])
def test_missing_dates_mismatched_columns_and_conflicting_values_are_rejected(source):
    with display_clock(NOW):
        result = parse_sbs(source)
    assert result.error
    assert "last_available" not in result.data


@pytest.mark.parametrize("value", ["", "SBS", "SBS None", "--"])
def test_all_blank_table_cells_are_missing_not_parser_errors(value):
    sheet = imported(table(["12/09/26 0904", "12/10/26 1000"], [value, value]))
    assert rendered(sheet) == "SBS: None"


def test_identical_duplicate_table_values_are_not_a_conflict():
    source = table(["12/09/26 0904"], ["SBS -1"])
    assert rendered(imported(source + "\n" + source)) == "SBS target: -1 [12/09/2026 09:04]"


def test_score_label_is_preserved_and_does_not_become_a_target():
    source = table(["12/09/26 0904"], ["SBS 0"], "State Behavioral Scale (SBS)")
    assert rendered(imported(source)) == "SBS: 0 [12/09/2026 09:04]"


@pytest.mark.parametrize("mode", ["", PC])
def test_future_dated_values_are_never_printed_even_with_invasive_mode(mode):
    assert rendered(imported(dated_source(NOW + timedelta(hours=2)), mode)) == "SBS: None"


def test_future_column_does_not_replace_newest_valid_past_column():
    source = table(["12/09/26 0904", "12/11/26 1000"], ["SBS 0", "SBS -1"])
    assert rendered(imported(source)) == "SBS target: 0 [12/09/2026 09:04]"


@pytest.mark.parametrize("mode, expected", [("", "SBS: None"), (PC, "SBS target: -1 [12/08/2026]")])
def test_date_only_old_value_never_invents_a_midnight_display(mode, expected):
    assert rendered(imported(table(["12/08/26"], ["SBS -1"]), mode)) == expected


def test_recent_date_only_is_displayed_without_a_time():
    sheet = imported(table(["12/09/26"], ["SBS -1"]))
    assert rendered(sheet) == "SBS target: -1 [12/09/2026]"


def test_saved_source_survives_mode_changes_without_redating():
    sheet = imported(dated_source(NOW - timedelta(days=5)), PC)
    saved = deepcopy(sheet["sbs_observations"])
    assert "12/05/2026 12:00" in rendered(sheet)
    sheet["sbs_vent_mode"] = "BiLevel NIV"
    assert rendered(sheet) == "SBS: None"
    sheet["sbs_vent_mode"] = "NAVA"
    assert "12/05/2026 12:00" in rendered(sheet)
    assert sheet["sbs_observations"] == saved


def test_latest_respiratory_flow_mode_controls_old_sbs_exception():
    history = "\nAll Vent Modes:\n\t12/10/26 0600\t12/10/26 1000\nOther\nVent Mode\tPRVC\tBiLevel NIV"
    sheet = imported(dated_source(NOW - timedelta(days=5)), "PRVC", history=history)
    assert not recognized_vent_mode(sheet)
    assert rendered(sheet) == "SBS: None"


def test_explicitly_empty_k_is_none_but_untouched_room_stays_empty():
    fresh = new_sheet("P4102")
    assert sbs_display_rows(fresh, NOW) == []
    assert "SBS" not in automatic_vitals(fresh).get("Neurologic", "")
    assert rendered(imported("Target Arousal Level:")) == "SBS: None"


@pytest.mark.parametrize("mode", ["", PC])
def test_undated_legacy_values_never_gain_an_import_date(mode):
    sheet = imported("SBS Last 24 Hours: SBS 0\nLast SBS Ever: SBS -1", mode)
    assert rendered(sheet) == "SBS: None"


def test_newest_saved_dated_reading_beats_older_target_without_mutation():
    sheet = imported(dated_source(NOW - timedelta(days=2)), PC)
    sheet["sbs_observations"]["readings"] = [
        {"value": "0", "recorded_at": "12/10/2026 09:00", "include": True}]
    before = deepcopy(sheet)
    assert rendered(sheet) == "SBS: 0 [12/10/2026 09:00]"
    assert sheet == before


def test_dated_target_and_date_are_preserved_in_every_export():
    sheet = imported(dated_source(NOW - timedelta(hours=25), "0"), NIV, monitoring=True)
    before = deepcopy(sheet)
    expected = "SBS target: 0 [12/09/2026 11:00]"
    with display_clock(NOW):
        outputs = [handoff_text(sheet, NOW), without_style_tags(handoff_html(sheet, NOW)),
                   pdf_text(handoff_pdf(sheet, NOW)), pdf_text(handoffs_pdf([sheet], NOW))]
    for output in outputs:
        assert expected in output
        assert output.count("SBS target:") == 1
        assert "WAT-1 total score (0-12): 3" in output and "CAPD: 11" in output
    assert sheet == before


def test_pdf_cache_rebuilds_when_dated_noninvasive_sbs_crosses_48_hours():
    sheet = imported(dated_source(NOW - timedelta(hours=48)), NIV)
    after = NOW + timedelta(minutes=1)
    before = deepcopy(sheet)
    assert pdf_content_signature(sheet, NOW) != pdf_content_signature(sheet, after)
    cache = SessionPdfCache()
    first = cached_handoffs_pdf([sheet], cache, NOW)
    second = cached_handoffs_pdf([sheet], cache, after)
    assert "SBS target: -1 [12/08/2026 12:00]" in pdf_text(first)
    assert "SBS: None" in pdf_text(second)
    assert cache.stats["builds"] == 2
    assert sheet == before
