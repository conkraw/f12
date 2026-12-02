"""Synthetic AH boundaries and order-snapshot replacement regressions."""
from copy import deepcopy

import pytest

from active_orders import active_orders_text, capd_order_status
from capd import has_current_capd
from importing import import_replacement, import_sections
from import_review import diagnostic_text, review_summary, validate_import_warnings
from models import new_sheet, new_vault, validate_sheet
from parser import parse_smartphrase


SETTINGS = new_vault()["settings"]
MARKER = "ah" * 14 + "a"
REPORT = """Active Orders
Imaging
\tXR chest 1 view
\t\tFrequency: Daily
\t\tNumber of Occurrences: 7 Days
Lab
\tCBC and differential
\t\tFrequency: Daily
\t\tNumber of Occurrences: Until Specified
\tBLOOD GAS, VENOUS
\t\tFrequency: q12h
\t\tNumber of Occurrences: 3 Days
Nursing
\tCornell Assessment of Pediatric Delirium
\t\tFrequency: Until discontinued
\t\tNumber of Occurrences: Until Specified
\t\tOrder Comments: bid (4a - 4p), +/- 2 hours.
"""


def block(body=REPORT, marker=MARKER):
    return f"{marker}\n{body}\n{marker}"


def diagnoses():
    return "aaaaaaaa\nDiagnoses:\nSynthetic test condition\naaaaaaaa"


def imported_sheet():
    result = import_replacement("P4102", diagnoses() + "\n" + block(), SETTINGS)
    assert not result.errors
    assert result.sheet is not None
    return result.sheet


@pytest.mark.parametrize("marker", ["ah" * 4, MARKER, MARKER.upper()])
@pytest.mark.parametrize("heading", ["Active Orders", "Active IP Orders", "active ip orders:"])
def test_ah_boundaries_and_explicit_active_report_heading(marker, heading):
    report = REPORT.replace("Active Orders", heading, 1)
    result = parse_smartphrase(block(report, marker))
    assert "ah" not in result.invalid
    assert result.blocks["ah"] == report.rstrip("\n")


@pytest.mark.parametrize("body", ["", "Lab\n\tCBC", "Orders\n\tCBC"])
def test_ah_without_active_report_header_is_invalid(body):
    result = parse_smartphrase(block(body))
    assert "ah" in result.invalid


def test_nested_epic_categories_are_not_mistaken_for_smartphrase_sections():
    report = REPORT + """Diet
\tNPO diet
\t\tFrequency: Effective now
\t\tNumber of Occurrences: Until Specified
Code Status
\tFull code
\t\tFrequency: Continuous
\t\tNumber of Occurrences: Until Specified
ECG
\tECG 12 lead
\t\tFrequency: Once
\t\tNumber of Occurrences: 1 Occurrences
"""
    result = parse_smartphrase(block(report))
    assert "ah" not in result.invalid
    assert set(result.blocks) == {"ah"}


def test_unindented_order_comment_does_not_end_ah_boundary():
    report = REPORT + """\tMonitor intake and output
\t\tFrequency: q1h
\t\tNumber of Occurrences: Until Specified
\t\tOrder Comments: Follow local instructions.
Continue fluid monitoring.
"""
    result = parse_smartphrase(block(report))
    assert "ah" not in result.invalid
    assert "Continue fluid monitoring." in result.blocks["ah"]
    imported = import_replacement("P4102", block(report), SETTINGS)
    assert not imported.errors
    assert capd_order_status(imported.sheet) is True


def test_import_builds_compact_schedule_and_independent_capd_order_status():
    sheet = imported_sheet()
    assert capd_order_status(sheet) is True
    assert not has_current_capd(sheet)
    text = active_orders_text(sheet["active_orders"])
    for expected in ("CXR QD x 7 days", "CBC QD", "VBG Q12 x 3 days", "CAPD screening"):
        assert expected in text
    assert "Until discontinued" not in text
    assert "bid (4a" not in text
    validate_sheet(sheet)


def test_score_outside_active_report_does_not_create_a_capd_order():
    text = block("Active Orders\nLab\n\tMagnesium\n\t\tFrequency: Daily\n\t\tNumber of Occurrences: Until Specified")
    text += "\nyyyyyyyy\nCAPD: Cornell Assessment of Pediatric Delirium Score: 0\nyyyyyyyy"
    result = import_replacement("P4102", text, SETTINGS)
    assert not result.errors
    assert has_current_capd(result.sheet)
    assert capd_order_status(result.sheet) is False
    assert "CAPD screening" not in active_orders_text(result.sheet["active_orders"])


def test_header_only_empty_report_clears_previous_orders_with_explicit_no_order():
    sheet = imported_sheet()
    result = import_sections(sheet, block("Active Orders"), SETTINGS)
    assert not result.errors
    assert result.sheet["active_orders"] == {"schema": 1, "rows": [], "capd_ordered": False}
    assert capd_order_status(result.sheet) is False
    assert active_orders_text(result.sheet["active_orders"]) == ""


def test_partial_unrelated_import_keeps_order_snapshot_unchanged():
    sheet = imported_sheet()
    before = deepcopy(sheet["active_orders"])
    result = import_sections(sheet, "yyyyyyyy\nCAPD: 4\nyyyyyyyy", SETTINGS)
    assert not result.errors
    assert result.sheet["active_orders"] == before
    assert capd_order_status(result.sheet) is True
    assert has_current_capd(result.sheet)


def test_full_replacement_without_ah_does_not_carry_forward_order_status():
    old = imported_sheet()
    result = import_replacement("P4102", diagnoses(), SETTINGS)
    assert not result.errors
    assert result.sheet["id"] != old["id"]
    assert result.sheet.get("active_orders") is None
    assert capd_order_status(result.sheet) is None


@pytest.mark.parametrize("broken", [
    f"{MARKER}\n{REPORT}",
    f"{MARKER}\n{REPORT}\n{MARKER[:-1]}x",
    f"{MARKER[:-1]}x\n{REPORT}\n{MARKER}",
    block("Orders\nLab\n\tCBC"),
    block("Active Orders\nLab\n\tCBC\n\t\tFrequency: Daily"),
])
def test_invalid_ah_clears_prior_schedule_and_marks_order_status_unknown(broken):
    sheet = imported_sheet()
    result = import_sections(sheet, broken, SETTINGS)
    assert result.errors
    assert result.sheet["active_orders"] is None
    assert capd_order_status(result.sheet) is None
    flags = result.sheet["import_warnings"]["ah"]
    assert flags[0]["action"] == "active_orders_hidden"
    assert "CAPD order status" in diagnostic_text(flags[0])
    assert "CAPD order status unknown" in review_summary(result.sheet)
    validate_import_warnings(result.sheet["import_warnings"])
    validate_sheet(result.sheet)


def test_failed_ah_in_new_replacement_reports_no_prior_data_retained():
    bad = block("Active Orders\nLab\n\tCBC\n\t\tFrequency: Daily")
    result = import_replacement("P4102", diagnoses() + "\n" + bad, SETTINGS)
    assert result.sheet is not None
    assert result.errors
    assert result.sheet["active_orders"] is None
    flags = result.sheet["import_warnings"]["ah"]
    assert flags[0]["action"] == "not_imported"
    assert "No previous patient information was carried over" in diagnostic_text(flags[0])
    assert capd_order_status(result.sheet) is None


def test_valid_ah_recovers_from_previous_failed_snapshot():
    failed = import_sections(imported_sheet(), block("Wrong header"), SETTINGS).sheet
    assert "ah" in failed["import_warnings"]
    result = import_sections(failed, block(), SETTINGS)
    assert not result.errors
    assert "ah" not in result.sheet["import_warnings"]
    assert capd_order_status(result.sheet) is True


def test_two_active_order_reports_reject_the_whole_document():
    text = diagnoses() + "\n" + block() + "\n" + block()
    parsed = parse_smartphrase(text)
    assert "ah" in parsed.invalid
    result = import_replacement("P4102", text, SETTINGS)
    assert result.sheet is None
    assert result.errors
    assert result.diagnostics[0]["action"] == "nothing_changed"


def test_failed_ah_does_not_invalidate_an_independent_diagnosis_block():
    text = diagnoses() + f"\n{MARKER}\n{REPORT}"
    parsed = parse_smartphrase(text)
    assert parsed.diagnoses == ["Synthetic test condition"]
    assert "ah" in parsed.invalid
    assert "a" not in parsed.invalid
