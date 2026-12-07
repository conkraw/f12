"""Sanitize one recorded intermittent administration without inferring a dose.

The input is the Last Admin cell for one order. Only a scalar absolute amount,
its documented timestamp, and a known status are retained. Provider names and
raw cell text never enter the saved medication record. Infusion-rate handling
remains in infusion_rates.py.
"""
from __future__ import annotations

import re
from decimal import Decimal

from infusion_rates import valid_admin_time


DOSE_ADMIN_KEY = "dose_admin"
DOSE_ORDER_FIELDS = ("name", "dose", "route", "frequency")
DOSE_ADMIN_STATUSES = (
    "unavailable", "unreadable", "given", "held", "not_given",
    "not_administered", "refused", "missed", "stopped", "paused", "discontinued",
)
DOSE_ADMIN_LABELS = {
    "unavailable": "Not supplied", "unreadable": "Unclear entry",
    "given": "Last given", "held": "Held", "not_given": "Not given",
    "not_administered": "Not administered", "refused": "Refused",
    "missed": "Missed", "stopped": "Stopped", "paused": "Paused",
    "discontinued": "Discontinued",
}
_FIELDS = {"dose", "time", "status"}
_NUMBER = r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
_UNIT = r"(?:mg|mcg|[uµμ]g|ng|g|mEq|mmol|(?:milli)?units?|IU|mU|mL)"
_DOSE = re.compile(rf"({_NUMBER})\s*({_UNIT})", re.I)
_SPLIT = re.compile(r"\s+at\s+", re.I)
_GIVEN_PREFIX = re.compile(r"^given\b\s*:?\s*", re.I)
_STATUS = {
    "held": "held", "held by provider": "held",
    "not given": "not_given", "not administered": "not_administered",
    "refused": "refused", "missed": "missed", "stopped": "stopped",
    "paused": "paused", "discontinued": "discontinued",
}
_WEIGHT_DOSE = re.compile(r"(?:/\s*|\bper\s+)kg\b", re.I)
_RATE_DOSE = re.compile(r"(?:/|\bper\s+)\s*(?:min(?:ute)?s?|h(?:ou)?rs?|h)\b", re.I)
_CONTINUOUS = re.compile(r"\bcontinuous\b|\btitrat\w*", re.I)


def intermittent_order(row: dict) -> bool:
    """Exclude infusion and hourly/minute rates, including an explicit override.

    A scheduled mg/kg/day total can still have a recorded intermittent dose.
    It remains the ordered daily total and is never converted to a per-dose value.
    """
    return not (row.get("infusion_mode") == "infusion"
                or _CONTINUOUS.search(row.get("frequency", ""))
                or _RATE_DOSE.search(row.get("dose", "")))


def _empty(status: str = "unavailable") -> dict[str, str]:
    return {"dose": "", "time": "", "status": status}


def _absolute_dose(value: str) -> str | None:
    """Accept one source quantity only, with no unit or concentration conversion."""
    match = _DOSE.fullmatch(value)
    if match is None or len(match[1]) > 40:
        return None
    return match[1] + " " + match[2]


def parse_dose_admin(value: str) -> dict[str, str]:
    """Read a single dated Last Admin amount or an exact nongiven status.

    A bare amount without a valid timestamp does not establish administration.
    Weight-based amounts, rates, ranges, concentrations, multiple events, and
    extra commentary are deliberately unreadable rather than partially parsed.
    A known nongiven status is retained even when its timestamp is absent.
    """
    if not isinstance(value, str) or len(value) > 4000:
        return _empty("unreadable")
    text = re.sub(r"\s+", " ", value).strip()
    if not text or text in {"-", "--"}:
        return _empty()
    pieces = _SPLIT.split(text)
    if len(pieces) > 2:
        return _empty("unreadable")
    event = pieces[0].strip()
    stamp = pieces[1].strip() if len(pieces) == 2 else ""
    if len(stamp) > 200 or (len(pieces) == 2 and (not stamp or not valid_admin_time(stamp))):
        return _empty("unreadable")
    status = _STATUS.get(event.casefold())
    if status:
        return {"dose": "", "time": stamp, "status": status}
    dose = _absolute_dose(_GIVEN_PREFIX.sub("", event, count=1))
    if dose is None or not stamp:
        return _empty("unreadable")
    return {"dose": dose, "time": stamp, "status": "given"}


def validate_dose_admin(value: dict) -> None:
    """Validate the optional sanitized administration object in a saved row."""
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("A recorded medication administration has an invalid structure.")
    for field in _FIELDS:
        item = value[field]
        if not isinstance(item, str) or len(item) > 200 or any(c in item for c in "\r\n\t"):
            raise ValueError("A recorded medication administration contains invalid text.")
    dose, stamp, status = value["dose"], value["time"], value["status"]
    if status not in DOSE_ADMIN_STATUSES or not valid_admin_time(stamp):
        raise ValueError("The medication administration status or timestamp is invalid.")
    if status == "given":
        if not stamp or _absolute_dose(dose) is None:
            raise ValueError("A given medication needs one absolute dose and its recorded date and time.")
    elif dose:
        raise ValueError("A nongiven medication administration cannot contain a given dose.")
    if status in {"unavailable", "unreadable"} and stamp:
        raise ValueError("An unavailable medication administration cannot contain an event timestamp.")


def _same_absolute_dose(left: str, right: str) -> bool:
    """Suppress a repeated quantity without converting units or computing doses."""
    a, b = _DOSE.fullmatch(left.strip()), _DOSE.fullmatch(right.strip())
    if not a or not b:
        return False
    return (a[2].casefold() == b[2].casefold()
            and Decimal(a[1].replace(",", "")) == Decimal(b[1].replace(",", "")))


def dose_admin_summary(row: dict, *, include_matching: bool = False, compact: bool = False) -> str:
    """Keep a historical administration distinct from the current ordered dose.

    A weight-based order retains its separately documented absolute amount.
    Other orders show it when amounts differ or Last Admin records a nongiven
    event. Matching absolute amounts stay compact. Missing evidence never
    becomes a calculated administration, even if a weight is available.
    Compact handoff output omits the given label, timestamp and missing-value
    placeholder. Full source detail remains available in the medication editor.
    Explicit nongiven events retain their status and date to avoid suggesting
    that an earlier event changes the current order.
    """
    if not intermittent_order(row):
        return ""
    value = row.get(DOSE_ADMIN_KEY)
    weight_based = bool(_WEIGHT_DOSE.search(row.get("dose", "")))
    if value is None:
        return "Last given: UNK" if weight_based and not compact else ""
    validate_dose_admin(value)
    dose, stamp, status = value["dose"], value["time"], value["status"]
    if status in {"unavailable", "unreadable"}:
        return "Last given: UNK" if (weight_based or include_matching) and not compact else ""
    if status == "given":
        if not include_matching and not weight_based and _same_absolute_dose(row.get("dose", ""), dose):
            return ""
        if compact:
            return dose
        text = "Last given: " + dose
    else:
        text = "Last admin: " + DOSE_ADMIN_LABELS[status]
    return text + (" [" + stamp + "]" if stamp else "")
