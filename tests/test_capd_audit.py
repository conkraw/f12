"""Synthetic counts from printed service, SBS, and CAPD with no patient output."""
import csv
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest

from capd import parse_capd
from capd_audit import (LEGACY_RECORD_KEYS, RECORD_KEYS, REPORT_COLUMNS, audit_csv, audit_report_rows,
                        audit_snapshot, compliance_percentage, order_compliance_percentage,
                        validate_audit_record, validate_morning_audit_record, is_morning_audit)
from import_review import diagnostic
from lab_windows import EASTERN, display_clock
from models import new_sheet
from sbs import sbs_display_rows


AM = datetime(2026, 12, 1, 9, 0, tzinfo=EASTERN)


def sheet(index=0, *, service=None, capd=None, sbs=None, when=None, kind="score", ordered=None):
    result = new_sheet("R" + str(index))
    result["fields"]["Diagnoses"] = "SYNTHETIC_TRAINING_DIAGNOSIS"
    if service is not None:
        result["hospital_service"] = service
    if capd is not None:
        result["neuro_vitals"]["y"] = parse_capd("CAPD: " + str(capd)).rows
    if ordered is not None:
        result["active_orders"] = {"schema": 1, "rows": [], "capd_ordered": ordered}
    if sbs is not None:
        recorded_at = (when or AM - timedelta(hours=1)).strftime("%m/%d/%Y %H:%M")
        result["sbs_observations"] = {
            "readings": [], "notes": [],
            "last_available": {"value": str(sbs), "recorded_at": recorded_at,
                               "kind": kind, "include": True},
        }
    return result


def record(*, day=1, census=10, eligible=6, documented=3, order_evaluable=0, ordered=0):
    instant = AM.replace(day=day)
    return {
        "date": instant.date().isoformat(),
        "printed_at": instant.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "census": census, "eligible": eligible, "documented": documented,
        "order_evaluable": order_evaluable, "ordered": ordered,
    }


def failed(result, section):
    result["import_warnings"][section] = [diagnostic(section, "section_parse_failed")]
    return result


def test_example_uses_eligible_denominator_and_exclusions_are_a_union():
    source = [
        sheet(0, service="Ped Cardiothoracic Surgery", capd=10, sbs=-3),
        sheet(1, service="Peds Cardiothoracic Surgery", capd=0),
        sheet(2, capd=12, sbs=-2),
        sheet(3, capd=6, sbs=-3),
        sheet(4, capd=0), sheet(5, capd=8), sheet(6, capd=12),
        sheet(7), sheet(8), sheet(9),
    ]
    before = deepcopy(source)
    result = audit_snapshot(source, AM)
    assert result == record()
    assert compliance_percentage(result) == 50.0
    assert set(result) == RECORD_KEYS
    assert source == before
    assert "SYNTHETIC" not in repr(result)
    assert not set(result) & {"room", "rooms", "id", "patient", "service", "sbs", "capd"}


@pytest.mark.parametrize("service,excluded", [
    ("Ped Cardiothoracic Surgery", True),
    ("Peds Cardiothoracic Surgery", True),
    ("  PEDS  CARDIOTHORACIC   SURGERY  ", True),
    ("Ped\u00a0Cardiothoracic\u00a0Surgery", True),
    ("Ped Critical Care", False),
    ("Ped Cardiology", False),
    ("Ped Surgery", False),
    ("Pediatric Cardiothoracic Surgery", False),
    ("Ped Cardiothoracic Surgery Consult", False),
    ("CT Surgery", False),
    ("Unknown", False),
    (None, False),
])
def test_service_matching_is_exact_after_case_and_whitespace_normalization(service, excluded):
    result = audit_snapshot([sheet(service=service, capd=0)], AM)
    assert result["eligible"] == result["documented"] == int(not excluded)


def test_failed_service_import_does_not_exclude_using_a_retained_value():
    result = audit_snapshot([failed(sheet(service="Ped Cardiothoracic Surgery", capd=0), "a")], AM)
    assert result["eligible"] == result["documented"] == 1


@pytest.mark.parametrize("score", [-3, -2, -1, 0, 1, 2])
@pytest.mark.parametrize("kind", ["score", "target"])
def test_sbs_exclusion_follows_the_displayed_value_and_preserves_target_semantics(score, kind):
    patient = sheet(capd=0, sbs=score, kind=kind)
    shown = sbs_display_rows(patient, AM)
    assert shown[0]["label"] == ("SBS target" if kind == "target" else "SBS")
    result = audit_snapshot([patient], AM)
    assert result["eligible"] == result["documented"] == int(score not in (-2, -3))


@pytest.mark.parametrize("state", ["missing", "hidden", "failed", "undated", "future", "stale"])
def test_an_sbs_value_not_displayed_cannot_exclude_a_patient(state):
    patient = sheet(capd=0, sbs=-3)
    if state == "missing":
        patient.pop("sbs_observations")
    elif state == "hidden":
        patient["sbs_observations"]["last_available"]["include"] = False
    elif state == "failed":
        failed(patient, "k")
    elif state == "undated":
        patient["sbs_observations"]["last_available"]["recorded_at"] = ""
    elif state == "future":
        patient = sheet(capd=0, sbs=-3, when=AM + timedelta(hours=1))
    else:
        patient = sheet(capd=0, sbs=-3, when=AM - timedelta(hours=49))
    result = audit_snapshot([patient], AM)
    assert result["eligible"] == result["documented"] == 1


@pytest.mark.parametrize("age_hours,mode,expected", [
    (48, "", 0), (49, "", 1), (49, "PRVC", 0),
    (49, "Bilevel Non Invasive Ventilation", 1),
])
def test_sbs_cutoff_and_invasive_exception_match_the_printed_handoff(age_hours, mode, expected):
    patient = sheet(capd=0, sbs=-2, when=AM - timedelta(hours=age_hours))
    patient["sbs_vent_mode"] = mode
    assert audit_snapshot([patient], AM)["eligible"] == expected


def test_failed_respiratory_import_cannot_authorize_an_old_sbs_exclusion():
    patient = sheet(capd=0, sbs=-2, when=AM - timedelta(days=5))
    patient["sbs_vent_mode"] = "PRVC"
    failed(patient, "cd")
    assert audit_snapshot([patient], AM)["eligible"] == 1


def test_latest_sbs_wins_instead_of_lowest_score_in_history():
    patient = sheet(capd=0)
    patient["sbs_observations"] = {
        "readings": [
            {"value": "-3", "recorded_at": "12/01/2026 13:00", "include": True},
            {"value": "0", "recorded_at": "12/01/2026 15:00", "include": True},
        ], "notes": [],
    }
    assert audit_snapshot([patient], AM)["eligible"] == 1


@pytest.mark.parametrize("state,expected", [("zero", 1), ("high", 1), ("missing", 0),
                                            ("hidden", 0), ("failed", 0), ("notes_only", 0)])
def test_capd_requires_a_visible_structured_total_and_zero_counts(state, expected):
    patient = sheet(capd=12 if state == "high" else 0)
    if state in {"missing", "notes_only"}:
        patient["neuro_vitals"].pop("y")
    if state == "notes_only":
        patient["fields"]["Neurologic"] = "CAPD: 12"
    elif state == "hidden":
        patient["neuro_vitals"]["y"][0]["include"] = False
    elif state == "failed":
        failed(patient, "y")
    result = audit_snapshot([patient], AM)
    assert result["eligible"] == 1
    assert result["documented"] == expected


@pytest.mark.parametrize("instant,expected_date", [
    (datetime(2026, 12, 1, 4, 59, 59, tzinfo=timezone.utc), None),
    (datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc), "2026-12-01"),
    (datetime(2026, 12, 1, 16, 59, 59, tzinfo=timezone.utc), "2026-12-01"),
    (datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc), None),
    (datetime(2026, 7, 1, 4, 0, tzinfo=timezone.utc), "2026-07-01"),
    (datetime(2026, 7, 1, 15, 59, 59, tzinfo=timezone.utc), "2026-07-01"),
    (datetime(2026, 7, 1, 16, 0, tzinfo=timezone.utc), None),
    (datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc), "2026-03-08"),
    (datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc), "2026-11-01"),
    (datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc), "2026-11-01"),
    (datetime(2026, 12, 2, 4, 30, tzinfo=timezone.utc), None),
    (datetime(2026, 12, 2, 5, 0, tzinfo=timezone.utc), "2026-12-02"),
])
def test_morning_and_day_selection_use_eastern_time_including_dst(instant, expected_date):
    result = audit_snapshot([sheet(capd=0)], instant)
    if expected_date is None:
        assert result is None
    else:
        assert result["date"] == expected_date
        assert result["printed_at"] == instant.isoformat(timespec="microseconds")


def test_clock_context_is_shared_and_microseconds_are_retained():
    instant = AM.replace(microsecond=123456)
    with display_clock(instant):
        result = audit_snapshot([sheet(capd=0)])
    assert result["printed_at"] == "2026-12-01T14:00:00.123456+00:00"
    assert audit_snapshot([], instant) is None
    with pytest.raises(ValueError):
        audit_snapshot([sheet()], instant.replace(tzinfo=None))


def test_duplicate_rooms_invalid_sheets_and_excess_census_are_rejected():
    one = sheet()
    with pytest.raises(ValueError):
        audit_snapshot([one, deepcopy(one)], AM)
    broken = deepcopy(one)
    broken["unexpected_patient_field"] = "SYNTHETIC_SENTINEL"
    with pytest.raises(ValueError):
        audit_snapshot([broken], AM)
    with pytest.raises(ValueError):
        audit_snapshot([sheet(index) for index in range(101)], AM)
    with pytest.raises(ValueError):
        audit_snapshot({"R0": one}, AM)


@pytest.mark.parametrize("change", [
    {"room": "R0"}, {"patient_name": "SYNTHETIC_SENTINEL"},
    {"date": "2026-12-02"}, {"date": "12/01/2026"},
    {"printed_at": "2026-12-02T05:00:00.000000+00:00"},
    {"printed_at": "2026-12-01T16:00:00.000000-05:00"},
    {"printed_at": "2026-12-01T21:00:00+00:00"},
    {"printed_at": "2026-12-01T21:00:00.000000"},
    {"printed_at": "not a timestamp"}, {"printed_at": None},
    {"date": "0001-01-01", "printed_at": "0001-01-01T00:00:00.000000+00:00"},
    {"census": 0}, {"census": 101}, {"census": True}, {"census": 10.0},
    {"eligible": -1}, {"eligible": 11}, {"documented": -1},
    {"documented": 7}, {"documented": False},
])
def test_record_validation_rejects_identifiers_inconsistent_time_and_invalid_counts(change):
    invalid = dict(record(), **change)
    with pytest.raises(ValueError):
        validate_audit_record(invalid)


def test_record_requires_all_fields_and_validation_does_not_mutate():
    valid = record()
    before = deepcopy(valid)
    assert validate_audit_record(valid) is None
    assert valid == before
    for field in RECORD_KEYS:
        incomplete = dict(valid)
        incomplete.pop(field)
        with pytest.raises(ValueError):
            validate_audit_record(incomplete)


def test_zero_eligible_has_no_percentage_and_report_is_newest_first():
    records = [record(day=1), record(day=2, census=4, eligible=0, documented=0)]
    before = deepcopy(records)
    assert compliance_percentage(records[1]) is None
    rows = audit_report_rows(records)
    assert [row["Date"] for row in rows] == ["12/02/2026", "12/01/2026"]
    assert [row["Nursing documentation compliance"] for row in rows] == ["N/A", "50.0%"]
    assert [tuple(row) for row in rows] == [REPORT_COLUMNS, REPORT_COLUMNS]
    assert rows[1]["Patient census"] == 10
    assert rows[1]["Eligible for CAPD"] == 6
    assert rows[1]["CAPD documented"] == 3
    assert records == before


def test_csv_matches_report_and_empty_export_keeps_headers():
    records = [record(day=1), record(day=2, census=3, eligible=3, documented=2)]
    payload = audit_csv(records)
    assert isinstance(payload, bytes)
    rows = list(csv.DictReader(StringIO(payload.decode("utf-8"))))
    assert rows == [{key: str(value) for key, value in row.items()}
                    for row in audit_report_rows(records)]
    assert rows[0]["Nursing documentation compliance"] == "66.7%"
    empty = list(csv.reader(StringIO(audit_csv([]).decode("utf-8"))))
    assert empty == [list(REPORT_COLUMNS)]


@pytest.mark.parametrize("legacy", [False, True])
def test_old_afternoon_history_remains_readable_and_exportable(legacy):
    afternoon = record(day=1)
    afternoon["printed_at"] = "2026-12-01T21:00:00.000000+00:00"
    if legacy:
        afternoon = {key: value for key, value in afternoon.items() if key in LEGACY_RECORD_KEYS}
    morning = record(day=2)
    before = deepcopy([afternoon, morning])
    assert validate_audit_record(afternoon) is None
    assert not is_morning_audit(afternoon)
    assert is_morning_audit(morning)
    rows = audit_report_rows([afternoon, morning])
    assert [row["Date"] for row in rows] == ["12/02/2026", "12/01/2026"]
    assert [row["Nursing documentation compliance"] for row in rows] == ["50.0%", "50.0%"]
    csv_rows = list(csv.DictReader(StringIO(audit_csv([afternoon, morning]).decode("utf-8"))))
    assert len(csv_rows) == 2 and csv_rows[1]["Date"] == "12/01/2026"
    with pytest.raises(ValueError, match="morning"):
        validate_morning_audit_record(afternoon)
    assert [afternoon, morning] == before


@pytest.mark.parametrize("hour,minute,allowed", [(0, 0, True), (11, 59, True), (12, 0, False), (23, 59, False)])
def test_new_record_validation_enforces_morning_window(hour, minute, allowed):
    incoming = record()
    incoming["printed_at"] = AM.replace(hour=hour, minute=minute).astimezone(timezone.utc).isoformat(timespec="microseconds")
    assert validate_audit_record(incoming) is None
    if allowed:
        assert validate_morning_audit_record(incoming) is None
    else:
        with pytest.raises(ValueError, match="morning"):
            validate_morning_audit_record(incoming)
    assert audit_report_rows([]) == []


def test_documentation_and_orders_count_independently_with_the_same_eligible_denominator():
    source = [
        sheet(0, capd=0, ordered=False),
        sheet(1, ordered=True),
        sheet(2, capd=10, ordered=True),
        sheet(3, ordered=False),
    ]
    before = deepcopy(source)
    result = audit_snapshot(source, AM)
    assert result == record(census=4, eligible=4, documented=2, order_evaluable=4, ordered=2)
    assert compliance_percentage(result) == order_compliance_percentage(result) == 50.0
    assert source == before
    row = audit_report_rows([result])[0]
    assert row["CAPD documented"] == row["CAPD orders"] == 2
    assert row["Orders assessed"] == 4
    assert row["Nursing documentation compliance"] == row["Physician order compliance"] == "50.0%"


def test_missing_order_source_does_not_count_as_an_absent_order_or_shrink_the_denominator():
    source = [sheet(0, capd=0, ordered=True), sheet(1, capd=9), sheet(2, ordered=False)]
    result = audit_snapshot(source, AM)
    assert result["eligible"] == 3
    assert result["documented"] == 2
    assert result["order_evaluable"] == 2 and result["ordered"] == 1
    assert compliance_percentage(result) == pytest.approx(200 / 3)
    assert order_compliance_percentage(result) is None
    row = audit_report_rows([result])[0]
    assert row["Orders assessed"] == 2 and row["CAPD orders"] == 1
    assert row["Physician order compliance"] == "N/A"


def test_failed_new_order_import_cannot_count_a_retained_capd_order():
    patient = failed(sheet(capd=0, ordered=True), "ah")
    result = audit_snapshot([patient], AM)
    assert result["documented"] == 1
    assert result["order_evaluable"] == result["ordered"] == 0
    assert order_compliance_percentage(result) is None


def test_capd_notes_and_scores_do_not_establish_a_physician_order():
    patient = sheet(capd=8, ordered=False)
    patient["fields"]["Neurologic"] = "Cornell Assessment of Pediatric Delirium: 8"
    result = audit_snapshot([patient], AM)
    assert result["documented"] == result["order_evaluable"] == 1
    assert result["ordered"] == 0
    assert order_compliance_percentage(result) == 0.0


def test_eligibility_exclusions_apply_to_both_order_counts():
    source = [
        sheet(0, service="Peds Cardiothoracic Surgery", capd=0, ordered=True),
        sheet(1, sbs=-2, capd=0, ordered=True),
        sheet(2, sbs=-3, capd=0, ordered=True),
        sheet(3, service="Ped Critical Care", capd=0, ordered=False),
    ]
    result = audit_snapshot(source, AM)
    assert result["census"] == 4
    assert result["eligible"] == result["documented"] == result["order_evaluable"] == 1
    assert result["ordered"] == 0 and order_compliance_percentage(result) == 0.0


def test_no_eligible_patients_has_no_order_percentage_even_when_coverage_is_zero():
    result = audit_snapshot([sheet(sbs=-2, ordered=True)], AM)
    assert result["eligible"] == result["order_evaluable"] == result["ordered"] == 0
    assert order_compliance_percentage(result) is None


def test_legacy_records_remain_valid_without_inventing_historical_order_data():
    legacy = {key: value for key, value in record().items() if key in LEGACY_RECORD_KEYS}
    before = deepcopy(legacy)
    validate_audit_record(legacy)
    assert compliance_percentage(legacy) == 50.0
    assert order_compliance_percentage(legacy) is None
    row = audit_report_rows([legacy])[0]
    assert row["Orders assessed"] == row["CAPD orders"] == row["Physician order compliance"] == "N/A"
    assert row["Nursing documentation compliance"] == "50.0%"
    assert legacy == before


@pytest.mark.parametrize("change", [
    {"order_evaluable": True}, {"order_evaluable": -1}, {"order_evaluable": 7},
    {"order_evaluable": 6.0}, {"ordered": True}, {"ordered": -1},
    {"ordered": 2}, {"ordered": "0"},
])
def test_invalid_order_counts_fail_validation(change):
    with pytest.raises(ValueError):
        validate_audit_record(dict(record(), **change))


def test_report_and_csv_preserve_mixed_historical_and_current_order_coverage():
    old = {key: value for key, value in record(day=1).items() if key in LEGACY_RECORD_KEYS}
    current = record(day=2, eligible=6, order_evaluable=6, ordered=4)
    partial = record(day=3, eligible=6, order_evaluable=4, ordered=3)
    rows = audit_report_rows([old, current, partial])
    assert [row["Physician order compliance"] for row in rows] == ["N/A", "66.7%", "N/A"]
    assert [row["Orders assessed"] for row in rows] == [4, 6, "N/A"]
    assert [row["CAPD orders"] for row in rows] == [3, 4, "N/A"]
    exported = list(csv.DictReader(StringIO(audit_csv([old, current, partial]).decode())))
    assert exported == [{key: str(value) for key, value in row.items()} for row in rows]
