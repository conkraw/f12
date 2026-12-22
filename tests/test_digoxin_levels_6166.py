"""Synthetic regressions for a dated digoxin level beneath the active drug."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO

import pytest
from pypdf import PdfReader

from categories import apply_category_rules, save_category, set_category_rule
from digoxin_levels import digoxin_anchor, digoxin_summary, latest_digoxin_level
from exports import handoff_html, handoff_pdf, handoff_text, handoffs_pdf
from import_review import diagnostic
from lab_windows import display_clock, laboratory_data
from labs import canonical, parse_labs
from medications import parse_medications
from models import fields_with_medications, new_sheet, new_vault


NOW = datetime(2026, 12, 21, 18, tzinfo=timezone.utc)
TODAY = "12/21/2026 0800"
YESTERDAY = "12/20/2026 0900"
LEVEL_LABEL = "Digoxin level:"


def order(name="digoxin oral solution", dose="50 mcg"):
    result = parse_medications(name + "\t" + dose + "\tOral\tq12h")
    assert not result.error, result.error
    row = result.rows[0]
    row["section"] = "Cardiovascular"
    return row


def sheet_with(*rows, medication=True, room="P4102"):
    sheet = new_sheet(room)
    sheet["admission_date"] = "12/01/2026"
    if rows:
        result = parse_labs("LABS:\nComponent\tValue\tDate\n" +
                            "\n".join("\t".join(row) for row in rows))
        assert not result.error, result.error
        sheet["labs"] = result.data
    if medication:
        sheet["medications"] = [order()]
    return sheet


def printed(sheet, fmt="text"):
    with display_clock(NOW):
        result = {"text": handoff_text, "html": handoff_html,
                  "pdf": handoff_pdf}[fmt](sheet, printed_at=NOW)
    if isinstance(result, bytes):
        return "\n".join(page.extract_text() for page in PdfReader(BytesIO(result)).pages)
    return result


@pytest.mark.parametrize("alias", ["DIGOXIN", "digoxin", "DIG", "Digoxin Level", "Digoxin, Serum"])
def test_explicit_lab_aliases_are_recognized_without_altering_source(alias):
    sheet = sheet_with((alias, "0.8 ng/mL", TODAY))
    before = deepcopy(sheet)
    assert digoxin_summary(sheet, NOW) == "Digoxin level: 0.8 ng/mL [" + TODAY + "]"
    assert latest_digoxin_level(sheet, NOW) is sheet["labs"]["rows"][0]
    assert sheet == before


@pytest.mark.parametrize("name", ["digoxin oral solution", "diGOXin (LANOXIN) tablet",
                                  "Lanoxin pediatric elixir", "Digox tablet"])
def test_generic_and_brand_medications_allow_the_result(name):
    sheet = sheet_with(("DIGOXIN", "0.7", TODAY))
    sheet["medications"] = [order(name)]
    assert digoxin_anchor(sheet, NOW) == sheet["medications"][0]["id"]
    assert digoxin_summary(sheet, NOW) == "Digoxin level: 0.7 [" + TODAY + "]"


@pytest.mark.parametrize("name", ["digoxin immune fab (DIGIFAB)", "Digibind", "DigiFab",
                                  "digitoxin tablet", "digoxinin unrelated product"])
def test_antidotes_and_unrelated_products_do_not_establish_digoxin_use(name):
    sheet = sheet_with(("DIGOXIN", "1.2", TODAY))
    sheet["medications"] = [order(name)]
    assert digoxin_anchor(sheet, NOW) == ""
    assert digoxin_summary(sheet, NOW) == ""
    assert LEVEL_LABEL not in printed(sheet)


@pytest.mark.parametrize("state", ["absent", "hidden", "excluded", "ignored", "held",
                                   "discontinued", "removed", "future", "failed_import"])
def test_level_is_not_attached_when_no_active_visible_order_is_available(state):
    sheet = sheet_with(("DIGOXIN", "0.8", TODAY))
    if state == "absent":
        sheet["medications"] = []
    elif state == "hidden":
        sheet["medications"][0]["hidden"] = True
    elif state == "excluded":
        sheet["medications"][0]["include"] = False
    elif state == "ignored":
        sheet["medications"][0]["section"] = "Ignore"
    elif state == "failed_import":
        sheet["import_warnings"]["b"] = [diagnostic("b", "section_parse_failed")]
    else:
        prefixes = {"held": "[Held by provider] ", "discontinued": "[Discontinued] ",
                    "removed": "[Removed] ", "future": "[START ON 12/22/2026] "}
        sheet["medications"][0]["name"] = prefixes[state] + "digoxin oral solution"
    before = deepcopy(sheet)
    assert digoxin_summary(sheet, NOW) == ""
    assert LEVEL_LABEL not in printed(sheet)
    assert any(canonical(row["component"]) == "DIGOXIN"
               for row in laboratory_data(sheet, NOW)["rows"])
    assert sheet == before


@pytest.mark.parametrize("reverse", [False, True])
def test_newest_actual_result_wins_across_aliases_and_source_order(reverse):
    rows = [("DIG", "0.5 ng/mL", YESTERDAY), ("Digoxin Level", "0.8 ng/mL (H)", TODAY)]
    if reverse:
        rows.reverse()
    sheet = sheet_with(*rows)
    before = deepcopy(sheet)
    assert digoxin_summary(sheet, NOW) == "Digoxin level: 0.8 ng/mL (H) [" + TODAY + "]"
    assert "0.5 ng/mL" not in printed(sheet)
    assert sheet == before


def test_latest_valid_measured_level_keeps_its_date_without_a_recency_or_admission_cutoff():
    sheet = sheet_with(("DIGOXIN", "0.6", "11/15/2026"))
    assert digoxin_summary(sheet, NOW) == "Digoxin level: 0.6 [11/15/2026]"
    assert "Digoxin level: 0.6 [11/15/2026]" in printed(sheet)


@pytest.mark.parametrize("value", ["Pending", "Cancelled", "Invalid", "Hemolyzed", "Unknown",
                                   "0.9 clotted", "0.9 (H) hemolyzed", "0.9 | 1.2"])
def test_status_or_unusable_result_does_not_replace_last_actual_measurement(value):
    sheet = sheet_with(("DIGOXIN", "0.6 ng/mL", YESTERDAY), ("DIGOXIN", value, TODAY))
    assert digoxin_summary(sheet, NOW) == "Digoxin level: 0.6 ng/mL [" + YESTERDAY + "]"
    sheet["labs"]["rows"] = sheet["labs"]["rows"][1:]
    assert digoxin_summary(sheet, NOW) == ""
    assert LEVEL_LABEL not in printed(sheet)


@pytest.mark.parametrize("state", ["missing", "excluded", "future_date", "future_time", "failed_import"])
def test_missing_or_ineligible_lab_does_not_create_a_drug_level_line(state):
    sheet = sheet_with(("DIGOXIN", "0.8", TODAY))
    if state == "missing":
        sheet["labs"]["rows"] = []
    elif state == "excluded":
        sheet["labs"]["rows"][0]["include"] = False
    elif state == "future_date":
        sheet["labs"]["rows"][0]["date"] = "12/22/2026"
    elif state == "future_time":
        sheet["labs"]["rows"][0]["date"] = "12/21/2026 1400"
    else:
        sheet["import_warnings"]["g"] = [diagnostic("g", "section_parse_failed")]
    assert digoxin_summary(sheet, NOW) == ""
    assert LEVEL_LABEL not in printed(sheet)


@pytest.mark.parametrize("fmt", ["text", "html", "pdf"])
def test_latest_level_prints_once_directly_under_the_first_eligible_drug(fmt):
    sheet = sheet_with(("DIGOXIN", "0.5", YESTERDAY), ("DIGOXIN", "0.8 ng/mL", TODAY))
    sheet["medications"] = [order("digoxin FIRST"), order("digoxin SECOND")]
    before = deepcopy(sheet)
    output = printed(sheet, fmt)
    assert output.count(LEVEL_LABEL) == 1
    assert output.index("FIRST") < output.index(LEVEL_LABEL) < output.index("SECOND")
    assert "0.8 ng/mL" in output and TODAY in output
    assert sheet == before
    assert not any(canonical(row["component"]) == "DIGOXIN"
                   for row in laboratory_data(sheet, NOW)["rows"])


def test_hidden_first_order_does_not_hide_the_level_beneath_an_active_second_order():
    sheet = sheet_with(("DIGOXIN", "0.8", TODAY))
    sheet["medications"] = [order("digoxin FIRST"), order("digoxin SECOND")]
    sheet["medications"][0]["hidden"] = True
    assert digoxin_anchor(sheet, NOW) == sheet["medications"][1]["id"]
    output = printed(sheet)
    assert "FIRST" not in output
    assert output.index("SECOND") < output.index(LEVEL_LABEL)
    assert output.count(LEVEL_LABEL) == 1


def test_level_follows_saved_custom_subcategory_and_does_not_cross_into_another_patient():
    settings = save_category(new_vault()["settings"], "Rhythm treatment", "Cardiovascular",
                             ident="custom:rhythm")
    settings = save_category(settings, "Cardiac glycoside", "Cardiovascular",
                             parent="custom:rhythm", ident="custom:glycoside")
    settings = set_category_rule(settings, "digoxin", "custom:glycoside")
    first = sheet_with(("DIGOXIN", "0.8", TODAY))
    first["medications"] = apply_category_rules([order("digoxin FIRST")], settings)
    second = sheet_with(room="P4104")
    second["medications"] = [order("digoxin SECOND")]
    before = deepcopy([first, second])
    with display_clock(NOW):
        fields = fields_with_medications(first)
        pdf = PdfReader(BytesIO(handoffs_pdf([first, second], printed_at=NOW, include_safety_cover=False)))
    body = fields["Cardiovascular"]
    assert body.index("Rhythm treatment") < body.index("Cardiac glycoside")
    assert body.index("FIRST") < body.index(LEVEL_LABEL)
    assert len(pdf.pages) == 2
    assert pdf.pages[0].extract_text().count(LEVEL_LABEL) == 1
    assert LEVEL_LABEL not in pdf.pages[1].extract_text()
    assert [first, second] == before
