"""Compact current respiratory cells without promoting historical settings.

Saved C/D support entries and included E observations are read independently.
There is no timestamp on individual FiO2 fields. Conflicting untimed values
therefore stay unknown instead of being ordered by their position in a list.
"""
from __future__ import annotations

from decimal import Decimal
import re

from noninvasive import validate_noninvasive
from ventilation import mode_rule, validate_ventilation
from ventilator_modes import control_family, spec, strip_setting_marker
from vitals import validate_vitals


_MISSING = {"", "-", "--", "none", "n/a", "na", "not recorded", "not documented",
            "no data recorded", "no results found"}
_NUMBER = r"[+]?(?:\d+(?:\.\d*)?|\.\d+)"
_PRESSURE_UNIT = r"cm\s*h[2₂](?:o|0)"
_UNITS = {
    "pressure": _PRESSURE_UNIT,
    "flow": r"l\s*/\s*min(?:ute)?s?",
    "nava": _PRESSURE_UNIT + r"\s*/\s*[uµμ]v",
    "percent": r"%",
}
_MANUAL_MODE_NOTE = "The first mode was edited after import. Verify the displayed order against the current settings."
_FIO2_LABEL = re.compile(
    r"^(?:(?P<latest>last|latest|most\s+recent)\s+)?fi\s*o[2₂](?:\s*\(\s*%\s*\))?$", re.I,
)
_FIO2_VALUE_PREFIX = re.compile(r"^fi\s*o[2₂](?:\s*\(\s*%\s*\))?\s*:\s*", re.I)


def _quantity(value, kind: str) -> str:
    """Read a complete recorded quantity, including its optional known unit."""
    if not isinstance(value, str):
        return "?"
    text = re.sub(r"\s+", " ", strip_setting_marker(value)).strip()
    if text.casefold().rstrip(".") in _MISSING:
        return "-"
    match = re.fullmatch(r"(" + _NUMBER + r")(?:\s*(?:" + _UNITS[kind] + r"))?", text, re.I)
    if not match:
        return "?"
    number = Decimal(match[1])
    if (kind in {"flow", "percent"} and number <= 0) or (kind == "percent" and number > 100):
        return "?"
    result = format(number, "f").rstrip("0").rstrip(".") if "." in format(number, "f") else format(number, "f")
    return result or "0"


def _field(values: dict, label: str, kind: str = "pressure") -> str:
    return _quantity(values.get(label, ""), kind)


def _invasive_label(snapshot: dict) -> str:
    family = control_family(snapshot["mode"])
    values = snapshot["values"]
    if family in {"PRVC", "PC"}:
        return family
    if family == "NAVA":
        return "NAVA " + _field(values, "NAVA level", "nava") + " P" + _field(values, "PEEP (cm H2O)")
    if family == "PS":
        pressure = _field(values, "PEEP (cm H2O)")
        support = _field(values, "Pressure Support (cm H2O)")
        return "CPAP " + ("PS" + support + "/P" + pressure if support != "-" else pressure)
    known = spec(snapshot["mode"])
    # Keep other supported families distinct, without adding their settings.
    return known[1] if known else family or "?"


def _noninvasive_label(item: dict) -> str:
    device, values = item["device"], item["values"]
    if device == "HFNC":
        flow = _field(values, "Flow", "flow")
        return "HFNC " + flow + ("L" if flow not in {"-", "?"} else "")
    if device == "BiPAP":
        return "BIPAP " + _field(values, "IPAP") + "/" + _field(values, "EPAP")
    if device == "CPAP":
        return "CPAP " + _field(values, "EPAP")
    if device == "NAVA NIV":
        label = "NAVA " + _field(values, "NAVA level", "nava")
        peep, epap = _field(values, "PEEP"), _field(values, "EPAP")
        if peep != "-":
            label += " P" + peep
        if epap != "-" and (peep == "-" or epap != peep):
            label += " E" + epap
        if peep == epap == "-":
            label += " P-"
        return label
    return {"Nasal cannula": "NC", "AVAPS NIV": "AVAPS"}.get(device, "?")


def _snapshot_fio2(snapshot: dict) -> str:
    values = snapshot["values"]
    # Match the existing current-setting display. Never substitute the observed
    # value when an explicitly supplied set value is unreadable.
    explicit = _quantity(values.get("FiO2 set (%)", ""), "percent")
    if explicit != "-":
        return explicit
    return _field(values, "FiO2 (%)", "percent")


def _support_snapshot(sheet: dict, warnings: dict) -> tuple[str, list[str], bool]:
    if any(key in warnings for key in ("c", "d", "cd")):
        return "?", [], True
    snapshot = sheet.get("ventilation")
    devices = sheet.get("noninvasive", [])
    try:
        validate_ventilation(snapshot)
        validate_noninvasive(devices)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "?", [], True
    if snapshot:
        if mode_rule(snapshot["mode"]) != "included":
            return "?", [], True
        source_mode = sheet.get("sbs_vent_mode")
        if source_mode is not None and (not isinstance(source_mode, str) or not source_mode.strip()):
            return "?", [], True
        history = snapshot.get("mode_history")
        if history and not history["latest_confirmed"]:
            manually_selected = not history["reported_at"] and _MANUAL_MODE_NOTE in history["notes"]
            if not manually_selected:
                return "?", [], True
    labels, percentages = [], []
    if snapshot:
        labels.append(_invasive_label(snapshot))
        percentages.append(_snapshot_fio2(snapshot))
    for item in devices:
        labels.append(_noninvasive_label(item))
        percentages.append(_field(item["values"], "FiO2", "percent"))
    if not labels:
        value = sheet.get("sbs_vent_mode", "")
        if value and isinstance(value, str) and value.strip():
            return "?", [], True
    return "\n".join(labels) if labels else "-", percentages, False


def _vital_fio2(sheet: dict, warnings: dict) -> tuple[list[str], bool, bool]:
    if "e" in warnings:
        return [], False, True
    rows = sheet.get("vitals", [])
    try:
        validate_vitals(rows)
    except (ValueError, TypeError, KeyError, AttributeError):
        return [], False, True
    latest, ordinary = [], []
    for row in rows:
        if not row["include"]:
            continue
        match = _FIO2_LABEL.fullmatch(row["label"].strip())
        if match is None:
            continue
        value = _FIO2_VALUE_PREFIX.sub("", row["value"].strip(), count=1)
        (latest if match["latest"] else ordinary).append(_quantity(value, "percent"))
    return latest or ordinary, bool(latest), False


def _one_fio2(values: list[str]) -> str:
    values = [value for value in values if value != "-"]
    if not values:
        return "-"
    unique = set(values)
    if "?" in unique or len(unique) > 1:
        return "?"
    value = values[0]
    return value if value == "-" else value + "%"


def face_respiratory(sheet: dict) -> dict[str, str]:
    """Return compact support and FiO2 cells without changing the saved sheet."""
    if not isinstance(sheet, dict):
        return {"respiratory_support": "?", "fio2": "?"}
    warnings = sheet.get("import_warnings") or {}
    if not isinstance(warnings, dict):
        return {"respiratory_support": "?", "fio2": "?"}
    support, support_values, support_unknown = _support_snapshot(sheet, warnings)
    observed, explicitly_latest, observations_unknown = _vital_fio2(sheet, warnings)
    if observations_unknown:
        fio2 = "?"
    elif explicitly_latest:
        fio2 = _one_fio2(observed)
    elif support_unknown:
        fio2 = _one_fio2(observed) if observed else "?"
    elif observed:
        # Neither ordinary E rows nor support list position establish recency.
        # A missing support FiO2 supplies no competing observation.
        fio2 = _one_fio2(observed + [value for value in support_values if value != "-"])
    else:
        fio2 = _one_fio2(support_values)
    return {"respiratory_support": support, "fio2": fio2}
