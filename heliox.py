"""Read only the current Heliox selection and its mixture from Epic section C."""
from __future__ import annotations

import re

from ventilator_modes import strip_setting_marker


_GAS = re.compile(r"Supplemental\s+Gases(?:\s*:\s*|\t+|$)(.*)", re.I)
_PERCENT = re.compile(r"Heliox\s+Percent(?:\s*:\s*|\t+|$)(.*)", re.I)
_STATUS = re.compile(r"Heliox(?:\s+On|\s+Status)?(?:\s*:\s*|\t+)(.*)", re.I)
_RATIO = re.compile(r"([1-9][0-9]?)\s*%?\s*/\s*([1-9][0-9]?)\s*%?")
_END = re.compile(r"(?:.*\bSettings|All Vent Modes|(?:Non[- ]?)?Invasive Ventilation)\s*:?", re.I)
_OFF = {"off", "none", "no", "false", "discontinued", "stopped"}


def _mixture(value: str) -> str:
    match = _RATIO.fullmatch(value)
    if not match or int(match[1]) + int(match[2]) != 100:
        return ""
    return f"{match[1]}/{match[2]}"


def validate_heliox(value: str) -> None:
    """An empty mixture means Heliox is selected but the ratio is unclear."""
    if not isinstance(value, str) or value != _mixture(value):
        raise ValueError("Invalid Heliox mixture.")


def parse_heliox(block: str | None) -> str | None:
    """Return None when unselected, otherwise the unambiguous charted mixture or ''."""
    # Use the complete C block even when there is no invasive ventilator mode.
    lines = [strip_setting_marker(raw.replace("：", ":"))
             for raw in (block or "").splitlines() if raw.strip()]
    lines.append("")  # A value may wrap onto the next line.
    selected = in_gas = False
    ratios = set()
    for i, line in enumerate(lines[:-1]):
        if gas := _GAS.fullmatch(line):
            value = strip_setting_marker(gas[1])
            if nested := _GAS.fullmatch(value):
                value = strip_setting_marker(nested[1])
            if not value:
                # Epic repeats empty headings before the actual selection.
                if _GAS.fullmatch(lines[i + 1]):
                    continue
                value = lines[i + 1]
            if value.casefold() != "heliox":
                return None
            selected = in_gas = True
        elif in_gas and _END.fullmatch(line):
            in_gas = False
        elif in_gas and (status := _STATUS.fullmatch(line)):
            if strip_setting_marker(status[1]).casefold() in _OFF:
                return None
        elif in_gas and (field := _PERCENT.fullmatch(line)):
            value = strip_setting_marker(field[1]) or lines[i + 1]
            if value.casefold() in _OFF:
                return None
            ratios.add(_mixture(value))
    if not selected:
        return None
    return ratios.pop() if len(ratios) == 1 else ""


def heliox_summary(sheet: dict) -> str:
    if "heliox_percent" not in sheet:
        return ""
    value = sheet["heliox_percent"]
    validate_heliox(value)
    return "Heliox " + value if value else "Heliox"
