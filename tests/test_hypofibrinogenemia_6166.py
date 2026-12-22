"""Synthetic checks for the requested fibrinogen problem cutoff."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO

import pytest
from pypdf import PdfReader

from exports import handoff_html, handoff_pdf, handoff_text
from lab_windows import display_clock
from labs import parse_labs
from models import new_sheet, validate_sheet
from note_findings import clinical_note_candidates
from problem_review import review_text, set_decision, suggestions


NOW = datetime(2026, 12, 21, 17, tzinfo=timezone.utc)
TODAY = "12/21/2026 0800"
YESTERDAY = "12/20/2026 0800"


def laboratory(*rows):
    sheet = new_sheet("P4102")
    sheet["admission_date"] = "12/01/2026"
    if rows:
        parsed = parse_labs("Labs:\n" + "\n".join("\t".join(row) for row in rows))
        assert not parsed.error, parsed.error
        sheet["labs"] = parsed.data
    return sheet


def problem_keys(sheet):
    return {row["key"] for row in suggestions(sheet, NOW)}


@pytest.mark.parametrize("component", ["FIB", "FIBRINOGEN"])
@pytest.mark.parametrize("value,expected", [
    ("0", True),
    ("150 (L)", True),
    ("199.9", True),
    ("199*", True),
    ("200", False),
    ("200 (L)", False),
    ("201 (L)", False),
    ("199 mg/dL", True),
    ("199 mg/dL (L)", True),
    ("200 mg/dL", False),
    ("<200", True),
    ("≤199", True),
    ("≤200", False),
    ("<201", False),
    (">150", False),
    ("≥150", False),
])
def test_strict_numeric_cutoff_and_aliases(component, value, expected):
    sheet = laboratory((component, value, TODAY))
    before = deepcopy(sheet)
    assert ("FIB_LOW" in problem_keys(sheet)) is expected
    assert ("Hypofibrinogenemia" in review_text(sheet, NOW)) is expected
    assert "coagulopathy" not in problem_keys(sheet)
    assert sheet == before


@pytest.mark.parametrize("value", [
    "Pending", "Cancelled", "Unknown", "NaN", "--", "-10 (L)",
    "150 pending", "150 (L) clotted", "150 (L) hemolyzed",
    "150 (H)", "150 (L) (H)", "150 mmol/L", "1.5 g/L", "0.15 g/dL",
])
def test_unusable_conflicting_or_incompatible_result_does_not_add_problem(value):
    assert "FIB_LOW" not in problem_keys(laboratory(("FIB", value, TODAY)))


def test_missing_fibrinogen_does_not_add_problem():
    assert "FIB_LOW" not in problem_keys(laboratory())


@pytest.mark.parametrize("newer", ["200", "220 (L)", "Pending", "150 (L) hemolyzed"])
@pytest.mark.parametrize("reverse", [False, True])
def test_latest_normal_or_unusable_result_suppresses_older_low_across_aliases(newer, reverse):
    rows = [("FIB", "100 (L)", YESTERDAY), ("FIBRINOGEN", newer, TODAY)]
    if reverse:
        rows.reverse()
    assert "FIB_LOW" not in problem_keys(laboratory(*rows))


@pytest.mark.parametrize("date", ["11/30/2026", "12/22/2026"])
def test_preadmission_or_future_result_does_not_add_problem(date):
    assert "FIB_LOW" not in problem_keys(laboratory(("FIB", "100", date)))


def test_excluded_result_and_lab_import_warning_suppress_problem():
    sheet = laboratory(("FIB", "100", TODAY))
    sheet["labs"]["rows"][0]["include"] = False
    assert "FIB_LOW" not in problem_keys(sheet)
    sheet["labs"]["rows"][0]["include"] = True
    sheet["import_warnings"] = {"g": "Not updated"}
    assert "FIB_LOW" not in problem_keys(sheet)


@pytest.mark.parametrize("inr,coagulopathy", [("1.5 (H)", False), ("1.6", True)])
def test_fibrinogen_problem_and_inr_coagulopathy_remain_separate(inr, coagulopathy):
    sheet = laboratory(("FIB", "199", TODAY), ("INR", inr, TODAY))
    keys = problem_keys(sheet)
    assert "FIB_LOW" in keys
    assert ("coagulopathy" in keys) is coagulopathy
    note_candidates = clinical_note_candidates(sheet, as_of=NOW)["candidates"]
    assert ("coagulopathy" in {row["id"] for row in note_candidates}) is coagulopathy


@pytest.mark.parametrize("value,expected", [("199", True), ("200 (L)", False)])
def test_handoff_exports_show_hypofibrinogenemia_only_below_cutoff(value, expected):
    sheet = laboratory(("FIB", value, TODAY))
    before = deepcopy(sheet)
    with display_clock(NOW):
        plain = handoff_text(sheet, printed_at=NOW)
        html = handoff_html(sheet, printed_at=NOW)
        pdf = PdfReader(BytesIO(handoff_pdf(sheet, printed_at=NOW)))
        pdf_text = "\n".join(page.extract_text() for page in pdf.pages)
    assert ("Problems: Hypofibrinogenemia" in plain) is expected
    assert ("Hypofibrinogenemia" in html) is expected
    assert ("Hypofibrinogenemia" in pdf_text) is expected
    assert sheet == before


def test_new_problem_supports_existing_review_decisions_and_changed_evidence():
    sheet = laboratory(("FIB", "199", TODAY))
    row = next(item for item in suggestions(sheet, NOW) if item["key"] == "FIB_LOW")
    assert row["label"] == "Hypofibrinogenemia"
    assert "199" in row["evidence"] and TODAY in row["evidence"]
    dismissed = set_decision(sheet, row["key"], row["fingerprint"], "dismissed", row["label"])
    validate_sheet(dismissed)
    assert "Hypofibrinogenemia" not in review_text(dismissed, NOW)
    dismissed["labs"]["rows"][0]["value"] = "150"
    assert "Hypofibrinogenemia" in review_text(dismissed, NOW)
