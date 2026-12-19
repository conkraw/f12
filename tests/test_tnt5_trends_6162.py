"""Synthetic troponin results from Section G through the cardiac handoff."""
from copy import deepcopy
from datetime import datetime
from html import unescape
import re

import fitz

from active_orders import lab_schedule_text, parse_active_orders
from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement
from lab_windows import EASTERN, cardiac_labs_summary, display_clock, laboratory_data
from models import fields_with_medications, new_vault


NOW = datetime(2026, 12, 17, 14, 30, tzinfo=EASTERN)


def imported(*rows):
    source = "\n".join(("gggggggg", "LABS:", "Lab Results", "Component\tValue\tDate", *rows, "gggggggg"))
    result = import_replacement("P4101", source, new_vault()["settings"])
    assert not result.errors and result.sheet is not None
    return result.sheet


def test_untimed_uses_newest_first_source_order_and_appears_once_in_cardiovascular():
    sheet = imported("\tNTPROBNP\t830 (H)\t12/16/2026",
                     "\tTNT5\t60 (H)\t12/17/2026",
                     "\tTNT5\t71 (H)\t12/17/2026")
    before = deepcopy(sheet)
    expected = "Troponin T: 71 (H) [12/17/2026] → 60 (H) [12/17/2026]"
    with display_clock(NOW):
        fields = fields_with_medications(sheet)
    assert expected in fields["Cardiovascular"]
    assert "NT-proBNP: 830 (H) [12/16/2026]" in fields["Cardiovascular"]
    assert "TNT5" not in fields["Lab Results / Trends"]
    assert not laboratory_data(sheet, NOW)["rows"]
    html = unescape(re.sub("<[^>]+>", "", handoff_html(sheet, NOW)))
    with fitz.open(stream=handoff_pdf(sheet, NOW), filetype="pdf") as pdf:
        printed = " ".join(page.get_text() for page in pdf)
    for output in (handoff_text(sheet, NOW), html, printed):
        assert " ".join(output.split()).count(expected) == 1
        assert output.count("Troponin T:") == 1
        assert "TNT5" not in output
    assert sheet == before


def test_equal_untimed_draws_on_the_same_date_remain_separate():
    sheet = imported("TNT5 41 12/17/26", "TNT5 41 12/17/26",
                     "TNT5 56 12/17/26", "TNT5 41 12/17/26")
    assert cardiac_labs_summary(sheet, NOW) == (
        "Troponin T: 41 [12/17/26] → 56 [12/17/26] → 41 [12/17/26] → 41 [12/17/26]"
    )


def test_all_dates_and_recorded_times_sort_chronologically_with_source_flags_and_units():
    sheet = imported("TNT5\t84 (H) ng/L\t12/17/26 10:15",
                     "TNT5\t92 ng/L (H)\t12/17/26 13:55",
                     "tnt5\t92 ng/L (H)\t12/12/26 10:00",
                     "TNT5 103 (H) 12/17/26 07:00")
    assert cardiac_labs_summary(sheet, NOW) == (
        "Troponin T: 92 ng/L (H) [12/12/26 10:00] → 103 (H) [12/17/26 07:00] "
        "→ 84 (H) ng/L [12/17/26 10:15] → 92 ng/L (H) [12/17/26 13:55]"
    )


def test_one_eligible_measurement_has_no_arrow_and_stale_results_are_suppressed():
    sheet = imported("TNT5\t<6 ng/L\t12/15/26", "TNT5\tPending\t12/16/26",
                     "TNT5\t90 canceled\t12/17/26", "TNT5\t130\t12/17/26 14:31",
                     "TNT5\t86\t12/17/26 12:00")
    sheet["labs"]["rows"][-1]["include"] = False
    assert cardiac_labs_summary(sheet, NOW) == "Troponin T: <6 ng/L [12/15/26]"
    sheet["import_warnings"]["g"] = []
    assert not cardiac_labs_summary(sheet, NOW)


def test_other_assays_and_scheduled_draws_do_not_supply_a_tnt5_measurement():
    sheet = imported("TNI\t4.3\t12/17/26", "TNT50\t88\t12/17/26", "TNT5 delta\t12\t12/17/26")
    orders = parse_active_orders("Active Orders\nLab\n\tTroponin T\n\t\tFrequency: q8h\n"
                                 "\t\tNumber of Occurrences: 2 Days")
    assert not orders.error
    sheet["active_orders"] = orders.data
    assert lab_schedule_text(sheet["active_orders"])
    assert not cardiac_labs_summary(sheet, NOW)
    assert [r["component"] for r in laboratory_data(sheet, NOW)["rows"]] == ["TNI", "TNT50", "TNT5 delta"]
