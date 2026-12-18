"""Synthetic Section G samples through text, HTML, and printed handoffs."""
from copy import deepcopy
from datetime import datetime

import fitz

from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement
from lab_windows import EASTERN, cardiac_labs_summary, laboratory_data
from models import new_vault


NOW = datetime(2026, 12, 17, 15, 30, tzinfo=EASTERN)


def imported(*rows):
    block = "\n".join(("gggggggg", "LABS:", "Component\tValue\tDate", *rows, "gggggggg"))
    result = import_replacement("P4101", block, new_vault()["settings"])
    assert not result.errors and result.sheet is not None
    return result.sheet


def test_complete_series_across_aliases_and_dates_in_all_handoffs():
    sheet = imported(
        "NT-proBNP\t1,200 pg/mL (H)\t12/17/26 09:00",
        "NTPROBNP\t1850 (H) pg/mL\t12/17/26 06:00",
        "proBNP 2930 12/01/26",
        "NT PRO BNP 1850 (H) pg/mL 12/17/26 06:00",
        "BNP 404 12/16/26",
    )
    before = deepcopy(sheet)
    expected = ("NT-proBNP: 2930 [12/01/26] → 1850 (H) pg/mL [12/17/26 06:00] "
                "→ 1,200 pg/mL (H) [12/17/26 09:00]")
    assert cardiac_labs_summary(sheet, NOW) == expected
    assert [r["component"] for r in laboratory_data(sheet, NOW)["rows"]] == ["BNP"]
    assert handoff_text(sheet, NOW).count(expected) == 1
    html = handoff_html(sheet, NOW)
    assert html.count("NT-proBNP:") == 1 and html.count("→") == 2
    with fitz.open(stream=handoff_pdf(sheet, NOW), filetype="pdf") as pdf:
        printed = " ".join(" ".join(page.get_text() for page in pdf).split())
    assert printed.count(expected) == 1
    assert sheet == before


def test_single_value_unchanged_and_invalid_or_hidden_levels_excluded():
    sheet = imported(
        "N-TERMINAL PROBNP: <50 12/01/26",
        "proBNP pending 12/14/26",
        "NT-proBNP\t99 canceled\t12/15/26",
        "NT-proBNP 326 12/17/26 15:31",
        "proBNP 571 12/16/26",
    )
    sheet["labs"]["rows"][-1]["include"] = False
    assert cardiac_labs_summary(sheet, NOW) == "NT-proBNP: <50 [12/01/26]"
    sheet["import_warnings"]["g"] = []
    assert not cardiac_labs_summary(sheet, NOW)


def test_same_day_without_times_uses_epic_order_and_different_dates_survive():
    sheet = imported("NT PRO BNP 130 12/17/26", "PRO-BNP 210 12/17/26", "proBNP 210 12/16/26")
    assert cardiac_labs_summary(sheet, NOW) == (
        "NT-proBNP: 210 [12/16/26] → 210 [12/17/26] → 130 [12/17/26]"
    )


def test_unrelated_assays_and_other_cardiac_windows_remain_separate():
    sheet = imported("BNP 140 12/17/26", "NT-proBNP ratio 400 12/16/26",
                     "METHB 2 12/01/26", "O2SATV 65 12/17/26")
    assert cardiac_labs_summary(sheet, NOW) == "SvO2: 65 [12/17/26]"
