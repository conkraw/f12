"""Anonymous CAPD counts from the same saved handoffs and clock used for printing.

Only full-census selection, successful export, and persistence are handled by
the caller. This module keeps no patient identifiers or source values in its
returned records.
"""
from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from io import StringIO

from capd import has_current_capd
from demographics import hospital_service_text
from lab_windows import EASTERN, clock, display_clock
from models import validate_sheet
from sbs import sbs_display_rows


RECORD_KEYS = frozenset({"date", "printed_at", "census", "eligible", "documented"})
REPORT_COLUMNS = (
    "Date", "Patient census", "Eligible for CAPD", "CAPD documented", "Compliance",
)
EXCLUDED_SERVICES = frozenset({
    "ped cardiothoracic surgery", "peds cardiothoracic surgery",
})


def _excluded_service(sheet: dict) -> bool:
    if not hospital_service_text(sheet):
        return False
    value = " ".join(sheet["hospital_service"].split()).casefold()
    return value in EXCLUDED_SERVICES


def _excluded_sbs(sheet: dict, printed_at: datetime) -> bool:
    return any(
        row["include"]
        and row["label"] in {"SBS", "SBS target"}
        and row["value"].partition(" [")[0] in {"-2", "-3"}
        for row in sbs_display_rows(sheet, printed_at)
    )


def audit_snapshot(sheets: list[dict], printed_at: datetime | None = None) -> dict | None:
    """Count eligible handoffs and their displayed CAPD totals during Eastern PM.

    Eligibility follows the printed hospital service and SBS value, including
    a value explicitly labelled SBS target. Zero is a documented CAPD score.
    """
    if not isinstance(sheets, list) or len(sheets) > 100:
        raise ValueError("The CAPD audit requires a list of at most 100 handoffs.")
    if not sheets:
        return None
    instant = clock(printed_at)
    rooms = set()
    for sheet in sheets:
        validate_sheet(sheet)
        if sheet["room"] in rooms:
            raise ValueError("A room cannot be counted twice in a CAPD audit.")
        rooms.add(sheet["room"])
    if instant.hour < 12:
        return None
    eligible = documented = 0
    with display_clock(instant):
        for sheet in sheets:
            if _excluded_service(sheet) or _excluded_sbs(sheet, instant):
                continue
            eligible += 1
            documented += int(has_current_capd(sheet))
    record = {
        "date": instant.date().isoformat(),
        "printed_at": instant.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "census": len(sheets),
        "eligible": eligible,
        "documented": documented,
    }
    validate_audit_record(record)
    return record


def validate_audit_record(record: dict) -> None:
    """Validate the exact anonymous daily-record schema without modifying it."""
    if not isinstance(record, dict) or set(record) != RECORD_KEYS:
        raise ValueError("The CAPD audit record has an invalid structure.")
    if not isinstance(record["date"], str) or not isinstance(record["printed_at"], str):
        raise ValueError("The CAPD audit date and print time are invalid.")
    try:
        day = date.fromisoformat(record["date"])
        stamp = datetime.fromisoformat(record["printed_at"])
    except ValueError:
        raise ValueError("The CAPD audit date and print time are invalid.") from None
    if (day.isoformat() != record["date"]
            or stamp.tzinfo is None
            or stamp.utcoffset() != timedelta(0)
            or stamp.isoformat(timespec="microseconds") != record["printed_at"]):
        raise ValueError("The CAPD audit print time must use UTC with microseconds.")
    try:
        eastern = stamp.astimezone(EASTERN)
    except (OverflowError, ValueError):
        raise ValueError("The CAPD audit print time is outside the supported calendar.") from None
    if eastern.hour < 12 or eastern.date() != day:
        raise ValueError("The CAPD audit must describe a PM print on its Eastern date.")
    if any(type(record[key]) is not int for key in ("census", "eligible", "documented")):
        raise ValueError("The CAPD audit counts must be whole numbers.")
    if not (1 <= record["census"] <= 100
            and 0 <= record["documented"] <= record["eligible"] <= record["census"]):
        raise ValueError("The CAPD audit counts are inconsistent.")


def compliance_percentage(record: dict) -> float | None:
    validate_audit_record(record)
    return 100.0 * record["documented"] / record["eligible"] if record["eligible"] else None


def audit_report_rows(records: list[dict]) -> list[dict]:
    """Return newest dates first with the same column order as the CSV export."""
    if not isinstance(records, list):
        raise ValueError("The CAPD audit report requires a list of records.")
    for record in records:
        validate_audit_record(record)
    rows = []
    for record in sorted(records, key=lambda item: item["date"], reverse=True):
        percentage = compliance_percentage(record)
        rows.append({
            "Date": date.fromisoformat(record["date"]).strftime("%m/%d/%Y"),
            "Patient census": record["census"],
            "Eligible for CAPD": record["eligible"],
            "CAPD documented": record["documented"],
            "Compliance": "N/A" if percentage is None else f"{percentage:.1f}%",
        })
    return rows


def audit_csv(records: list[dict]) -> bytes:
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=REPORT_COLUMNS)
    writer.writeheader()
    writer.writerows(audit_report_rows(records))
    return output.getvalue().encode("utf-8")
