"""Synthetic active-order schedules, source boundaries, and CAPD order evidence."""
from copy import deepcopy

import pytest

from active_orders import (active_orders_text, capd_order_status,
                           parse_active_orders, validate_active_orders)


def order(name, frequency="Daily", duration="Until Specified", extra=""):
    return ("\t" + name + "\n\t\tFrequency: " + frequency
            + "\n\t\tNumber of Occurrences: " + duration + "\n" + extra)


def report(category="Lab", *orders, header="Active Orders"):
    return header + "\n" + category + "\n" + "".join(orders)


def parsed(source):
    result = parse_active_orders(source)
    assert not result.error
    assert result.data is not None
    return result.data


def test_compact_schedule_preserves_frequency_duration_and_caps_without_capd_frequency():
    source = (report("Imaging", order("XR chest 1 view", duration="7 Days"))
              + "Lab\n" + order("CBC and differential")
              + order("BASIC METABOLIC PANEL")
              + order("BLOOD GAS, VENOUS", "q12h", "3 Days")
              + order("Magnesium")
              + "Nursing\n" + order("Cornell Assessment of Pediatric Delirium", "Until discontinued",
                                     extra="\t\tOrder Comments: bid (4a - 4p), +/- 2 hours.\n"))
    data = parsed(source)
    assert active_orders_text(data) == (
        "Labs: CBC QD, BMP QD, VBG Q12 x 3 days, Mg QD\n"
        "Imaging: CXR QD x 7 days\nCAPD screening")
    assert data["capd_ordered"] is True
    assert "bid" not in repr(data)
    assert "Until discontinued" not in active_orders_text(data)


def test_only_selected_information_is_saved_and_non_diagnostic_procedures_are_omitted():
    source = (report("Lab", order("CBC and differential"))
              + "Medications\n" + order("SYNTHETIC_MEDICATION", "q4h",
                                         extra="\t\tDose: 123 mg\n\t\tRoute: IV\n")
              + "Cardiac Cath\n" + order("Cardiac Catheterization", "Once", "1 Occurrences")
              + "Nursing\n" + order("Monitor intake and output", "q1h",
                                     extra="\t\tOrder Comments: SYNTHETIC_PRIVATE_COMMENT\n"))
    data = parsed(source)
    assert len(data["rows"]) == 1
    assert set(data) == {"schema", "rows", "capd_ordered"}
    assert set(data["rows"][0]) == {"category", "name", "frequency", "duration"}
    assert "SYNTHETIC" not in repr(data)
    assert "Cardiac" not in repr(data)


def test_microbiology_poc_gases_echo_and_ecg_are_included():
    source = (report("Microbiology", order("MRSA SURVEILLANCE (NP), ON ADMISSION", "q Mon", "30 Days"))
              + "Point of Care Testing\n"
              + order("POC CG8 VENOUS BY ISTAT (HMC, SJR, LMC, HSM, & HPD ONLY)", "Once", "1 Occurrences")
              + order("POC CG8 CAPILLARY BY ISTAT (HMC, LMC, & HPD ONLY)", "Once", "1 Occurrences")
              + "Point of Care Testing - Docked Device\n"
              + order("POC CG8 ARTERIAL BY ISTAT", "q6h", "3 Days")
              + "ECG\n" + order("ECG 12 lead")
              + "Echocardiography\n" + order("Pediatric Transthoracic Echo (TTE)", "Once", "1 Occurrences"))
    text = active_orders_text(parsed(source))
    assert "Labs: MRSA screen Mon x 30 days, VBG/CG8 x1, CBG/CG8 x1, ABG/CG8 Q6 x 3 days" in text
    assert "Imaging: ECG QD, Echo x1" in text


def test_am_draw_is_not_changed_to_daily_and_occurrences_are_not_days():
    source = report("Lab", order("BASIC METABOLIC PANEL", "AM draw", "1 Weeks"),
                    order("CBC and differential", "AM draw", "1 Occurrences"),
                    order("Digoxin Level", "Daily", "30 Occurrences"))
    assert active_orders_text(parsed(source)) == (
        "Labs: BMP AM draw x 1 week, CBC AM draw x1, Digoxin QD x 30 draws")


def test_occurrences_for_imaging_are_not_called_draws():
    source = report("Imaging", order("XR chest 1 view", "Daily", "3 Occurrences"))
    assert active_orders_text(parsed(source)) == "Imaging: CXR QD x 3 studies"


@pytest.mark.parametrize("raw,expected", [
    ("q Mon/Thurs", "Mon/Thu"), ("q week", "Weekly"), ("Every other day", "QOD"),
    ("q12h PRN", "Q12 PRN"), ("Every 8 hours", "Q8"), ("Daily PRN", "QD PRN"),
    ("BID", "BID"), ("AM draw", "AM draw"), ("PRN", "PRN"),
    ("at dialysis", "at dialysis"),
])
def test_schedule_abbreviations_preserve_prn_and_unknown_frequency(raw, expected):
    assert active_orders_text(parsed(report("Lab", order("Magnesium", raw)))) == "Labs: Mg " + expected


def test_unknown_test_names_and_qualifiers_remain_readable():
    source = report("Lab", order("SYNTHETIC_SPECIAL_ASSAY (Research ONLY)", "Once", "1 Occurrences"))
    assert active_orders_text(parsed(source)) == "Labs: SYNTHETIC_SPECIAL_ASSAY (Research ONLY) x1"


def test_exact_duplicates_collapse_but_distinct_source_names_and_schedules_survive():
    source = (report("Lab", order("CBC and differential", "STAT", "1 Occurrences"),
                     order("CBC auto differential", "Once", "1 Occurrences"),
                     order("CBC and differential", "Daily"))
              + "Echocardiography\n"
              + order("Pediatric Transthoracic Echo (TTE)", "Once", "1 Occurrences") * 2)
    data = parsed(source)
    assert len(data["rows"]) == 4
    assert active_orders_text(data) == "Labs: CBC STAT, CBC x1, CBC QD\nImaging: Echo x1"


@pytest.mark.parametrize("header", ["Active Orders", "Active IP Orders", "Active Inpatient Orders:"])
def test_explicit_header_with_no_orders_is_a_valid_negative(header):
    data = parsed(header)
    assert data == {"schema": 1, "rows": [], "capd_ordered": False}
    assert capd_order_status({"active_orders": data}) is False
    assert active_orders_text(data) == ""


@pytest.mark.parametrize("source", ["", "Lab\n" + order("CBC"), "Orders Placed This Encounter\nLab\n" + order("CBC"),
                                     "All Orders\nLab\n" + order("CBC"), "Active Orders\nCompleted Orders\n"])
def test_missing_or_ambiguous_active_header_returns_unknown(source):
    result = parse_active_orders(source)
    assert result.error
    assert result.data is None
    assert capd_order_status({"active_orders": result.data}) is None


@pytest.mark.parametrize("broken", [
    "\tCBC\n", "\tCBC\n\t\tFrequency: Daily\n", "\tCBC\n\t\tFrequency: \n\t\tNumber of Occurrences: 7 Days\n",
    "CBC\n\t\tFrequency: Daily\n\t\tNumber of Occurrences: 7 Days\n",
    "\t\tFrequency: Daily\n\t\tNumber of Occurrences: 7 Days\n",
    "\tCBC\n\tFrequency: Daily\n\t\tNumber of Occurrences: 7 Days\n",
])
def test_truncated_or_damaged_relevant_entry_fails_closed(broken):
    result = parse_active_orders("Active Orders\nLab\n" + broken)
    assert result.error
    assert result.data is None


def test_truncated_capd_does_not_become_an_active_order_or_a_negative():
    result = parse_active_orders("Active Orders\nNursing\n\tCornell Assessment of Pediatric Delirium\n\t\tFrequency: Until discontinued\n")
    assert result.error
    assert result.data is None


@pytest.mark.parametrize("status", ["Discontinued", "Completed", "Canceled", "Unknown"])
def test_explicit_incompatible_order_status_fails_closed(status):
    result = parse_active_orders(report("Lab", order("CBC", extra="\t\tStatus: " + status + "\n")))
    assert result.error
    assert result.data is None


def test_active_status_is_accepted_but_conflicting_frequency_is_rejected():
    assert parsed(report("Lab", order("CBC", extra="\t\tOrder Status: Active\n")))["rows"]
    result = parse_active_orders(report("Lab", order("CBC", extra="\t\tFrequency: q12h\n")))
    assert result.error
    assert result.data is None


def test_discontinued_capd_title_is_unknown_not_positive_or_negative():
    result = parse_active_orders(report("Nursing", order("Cornell Assessment of Pediatric Delirium (Discontinued)")))
    assert result.error
    assert result.data is None


@pytest.mark.parametrize("name", ["CAPD: Cornell Assessment of Pediatric Delirium Score: 9", "CAPD score", "Monitor intake and output"])
def test_documentation_labels_and_comment_mentions_do_not_establish_an_order(name):
    source = report("Nursing", order(name, "q1h", extra=(
        "\t\tOrder Comments: Cornell Assessment of Pediatric Delirium\n"
        "\t\tCornell Assessment of Pediatric Delirium\n"
        "SYNTHETIC_UNINDENTED_COMMENT\n")))
    data = parsed(source)
    assert data["capd_ordered"] is False
    assert active_orders_text(data) == ""


def test_order_and_score_are_independent_and_warning_presence_always_means_unknown():
    data = parsed(report("Nursing", order("Cornell Assessment of Pediatric Delirium", "Until discontinued")))
    assert capd_order_status({"active_orders": data}) is True
    assert capd_order_status({"neuro_vitals": {"y": [{"label": "CAPD", "value": "0"}]}}) is None
    assert capd_order_status({"active_orders": data, "import_warnings": {"ah": []}}) is None
    assert capd_order_status({"active_orders": data, "import_warnings": {"y": ["failed"]}}) is True


def test_tabs_spaces_and_crlf_preserve_order_structure():
    source = report("Lab", order("BASIC METABOLIC PANEL", "Daily", "7 Days"))
    assert parsed(source) == parsed(source.expandtabs(4).replace("\n", "\r\n"))


@pytest.mark.parametrize("mutate", [
    lambda x: x.update(raw_text="SYNTHETIC_PRIVATE_TEXT"),
    lambda x: x.update(schema=True),
    lambda x: x.update(capd_ordered=1),
    lambda x: x["rows"][0].update(category=[]),
    lambda x: x["rows"][0].update(name=""),
    lambda x: x["rows"][0].update(frequency="Daily\nPRIVATE"),
    lambda x: x["rows"][0].update(comments="SYNTHETIC_PRIVATE_TEXT"),
])
def test_validation_rejects_extra_fields_invalid_flags_and_bad_row_text(mutate):
    data = deepcopy(parsed(report("Lab", order("CBC"))))
    mutate(data)
    with pytest.raises(ValueError):
        validate_active_orders(data)
    assert capd_order_status({"active_orders": data}) is None


def test_optional_legacy_data_does_not_claim_order_absence():
    validate_active_orders(None)
    assert active_orders_text(None) == ""
    assert capd_order_status({}) is None
    assert capd_order_status(None) is None
