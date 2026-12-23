"""Compact recorded screening results and active therapy orders for the face page.

These cells describe saved results and orders, not infection diagnoses or care
already performed. RVP Neg means all reported results in the newest eligible
cohort are explicitly negative and included, not an exhaustive assay roster.
"""
from __future__ import annotations

from datetime import datetime
import re

from active_orders import _visible_active_orders
from labs import canonical, date_parts, MRSA_COMPONENTS, validate_labs
from lab_windows import clock, eligible_time, ordered
from mrsa import NEGATIVE_SCREEN
from viral import (FLAGS, component_key, positive_names, result_status,
                   validate_viral_panel)


_MRSA_POSITIVE = re.compile(
    r"(?:(?:(?:MRSA(?:\s+DNA)?|MRSADNA|MRSANPADM)\s*:?\s*)?"
    r"(?:detected|positive)|MRSA\s+isolated)\.?", re.I,
)
_PANEL_NAMES = {
    "rvp", "respiratory viral panel", "rapid viral panel", "respiratory virus panel",
    "respiratory pathogen panel", "respiratory pathogens panel",
}
_VIRAL_SHORT_NAMES = {
    "rhinovirus/enterovirus": "Rhino/entero",
    "human rhinovirus/enterovirus": "Rhino/entero",
    "human rhinovirus / enterovirus": "Rhino/entero",
    "rhinovirus": "Rhino", "adenovirus": "Adeno",
    "influenza a": "Flu A", "influenza b": "Flu B",
    "human metapneumovirus": "HMPV", "hmpv": "HMPV",
    "respiratory syncytial virus": "RSV", "rsv": "RSV",
    "parainfluenza 1": "PIV1", "parainfluenza 2": "PIV2",
    "parainfluenza 3": "PIV3", "parainfluenza 4": "PIV4",
}


def _status_text(value: str) -> str:
    text = component_key(FLAGS.sub("", value).strip()).rstrip(".")
    if text in {"pending", "result pending", "results pending", "in process", "in progress"}:
        return "Pending"
    if text in {"indeterminate", "equivocal", "inconclusive"}:
        return "Indet"
    if text in {"invalid", "uninterpretable"}:
        return "Invalid"
    if text in {"cancelled", "canceled"}:
        return "Cancelled"
    if text in {"not performed", "not tested", "test not performed", "not done"}:
        return "Not done"
    return "?"


def _latest_cohort(rows: list[dict]) -> list[dict]:
    """Use collection dates/times without imposing an order on untimed ties."""
    if not rows:
        return []
    latest_day = max(date_parts(row["date"])[0].date() for row in rows)
    recent = [row for row in rows if date_parts(row["date"])[0].date() == latest_day]
    if all(date_parts(row["date"])[1] for row in recent):
        latest_time = max(date_parts(row["date"])[0] for row in recent)
        recent = [row for row in recent if date_parts(row["date"])[0] == latest_time]
    return recent


def _mrsa_value(value: str) -> str:
    clean = FLAGS.sub("", value).strip()
    if NEGATIVE_SCREEN.fullmatch(clean):
        return "Neg"
    if _MRSA_POSITIVE.fullmatch(clean):
        return "Pos"
    return _status_text(clean)


def _mrsa_screen(sheet: dict, now: datetime) -> str:
    if "g" in (sheet.get("import_warnings") or {}):
        return "?"
    if "labs" not in sheet:
        return "-"
    data = sheet["labs"]
    try:
        validate_labs(data)
        rows = ordered([row for row in data["rows"]
                        if row["include"] and canonical(row["component"]) in MRSA_COMPONENTS
                        and eligible_time(row, now)])
        recent = _latest_cohort(rows)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "?"
    if not recent:
        return "-"
    values = {_mrsa_value(row["value"]) for row in recent}
    return next(iter(values)) if len(values) == 1 else "?"


def _is_panel_summary(row: dict) -> bool:
    return any(component_key(row[key]).rstrip(":") in _PANEL_NAMES for key in ("component", "name"))


def _rvp(sheet: dict, now: datetime) -> str:
    if "o" in (sheet.get("import_warnings") or {}):
        return "?"
    if "viral_panel" not in sheet:
        return "-"
    data = sheet["viral_panel"]
    try:
        validate_viral_panel(data)
        # Choose the newest reported cohort before applying exclusions. An
        # excluded newer result must not bring an older positive back to print.
        recent = _latest_cohort([row for row in data["rows"] if eligible_time(row, now)])
        rows = [row for row in recent if row["include"]]
        if not rows:
            return "-"
        timed = [date_parts(row["date"])[1] for row in recent]
        if any(timed) and not all(timed):
            return "?"
        summary = [row for row in rows if _is_panel_summary(row)]
        targets = [row for row in rows if not _is_panel_summary(row)]
        names = positive_names({"rows": targets})
    except (ValueError, TypeError, KeyError, AttributeError):
        return "?"
    summary_states = {result_status(row["result"]) for row in summary}
    target_states = {result_status(row["result"]) for row in targets}
    # The O source reports individual targets, often without a separate panel
    # summary. Summarize the reported cohort only, without inventing missing
    # assays or allowing an excluded result to create a negative display.
    if (summary_states | target_states) == {"negative"} and len(rows) == len(recent):
        return "Neg"
    if "negative" in summary_states:
        # A panel-negative summary cannot overrule a conflicting positive or
        # unresolved result, or an excluded row, in the same reported cohort.
        return "?"
    if names:
        compact = list(dict.fromkeys(_VIRAL_SHORT_NAMES.get(component_key(name), name) for name in names))
        if "unresolved" in summary_states | target_states:
            compact.append("?")
        return ", ".join(compact)
    if summary_states == {"positive"} and "unresolved" not in target_states:
        return "Pos"
    if "unresolved" in summary_states | target_states:
        statuses = {_status_text(row["result"]) for row in rows
                    if result_status(row["result"]) == "unresolved"}
        return next(iter(statuses)) if len(statuses) == 1 else "?"
    return "?"


def _pt_ot(sheet: dict) -> str:
    data = _visible_active_orders(sheet)
    if data is None:
        return "?"
    return "/".join(data.get("therapy_orders", [])) or "No"


def face_screening(sheet: dict, as_of: datetime | None = None) -> dict[str, str]:
    """Return display cells from included recorded results and visible orders."""
    now = clock(as_of)
    return {"mrsa_screen": _mrsa_screen(sheet, now), "rvp": _rvp(sheet, now), "pt_ot": _pt_ot(sheet)}
