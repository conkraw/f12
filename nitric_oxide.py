"""Read only the explicit supplemental gas and the NO setpoint from section C."""
from __future__ import annotations

from decimal import Decimal
import re

from ventilator_modes import strip_setting_marker


_GAS = re.compile(r"Supplemental\s+Gases(?:\s*:\s*|\t+|$)(.*)", re.I)
_NITRIC = re.compile(r"Nitric\s+Oxide", re.I)
_SET = re.compile(r"Parts\s+per\s+Million\s+Nitric\s+Oxide\s+Set(?:\s*:\s*|\t+|$)(.*)", re.I)
_END = re.compile(r"(?:.*\bSettings|All Vent Modes|(?:Non[- ]?)?Invasive Ventilation)\s*:?", re.I)
_NUMBER = r"(?:[0-9]{1,9}(?:\.[0-9]{1,9})?|\.[0-9]{1,9})"
# The exact Set label already specifies parts per million. Some Epic exports
# repeat the unit in the value, while others contain only the number.
_PPM = re.compile(r"(" + _NUMBER + r")(?:\s*ppm)?", re.I)


def validate_nitric_oxide(ppm: str) -> None:
    """An empty string means NO was named but its setting was unclear."""
    if not isinstance(ppm, str) or (ppm and (not re.fullmatch(_NUMBER, ppm) or Decimal(ppm) <= 0)):
        raise ValueError("The nitric oxide setpoint is invalid.")


def parse_nitric_oxide(block: str | None) -> str | None:
    """Return the unique setpoint, an empty string for unclear settings, or None for no NO."""
    # Use the original C block. Selecting a vent mode can discard the gas
    # subsection after the All Vent Modes table, including for NIV patients.
    lines = [strip_setting_marker(raw.replace("：", ":")) for raw in (block or "").splitlines() if raw.strip()]
    lines.append("")  # Allow a field's value to wrap onto the next line.
    named = in_nitric = False
    settings = set()
    for i, line in enumerate(lines[:-1]):
        gas = _GAS.fullmatch(line)
        if gas:
            # Epic can repeat the heading before the populated SmartLink.
            value = strip_setting_marker(gas[1])
            nested = _GAS.fullmatch(value)
            if nested:
                value = strip_setting_marker(nested[1])
            if not value and _NITRIC.fullmatch(lines[i + 1]):
                value = lines[i + 1]
            in_nitric = False
            if not value:
                continue
            if not _NITRIC.fullmatch(value):
                return None  # Another gas or explicit off status.
            named = in_nitric = True
        elif in_nitric and _END.fullmatch(line):
            in_nitric = False
        elif in_nitric and (field := _SET.fullmatch(line)):
            # Never substitute measured NO, NO2, FiO2, an alarm limit or a range.
            match = _PPM.fullmatch(strip_setting_marker(field[1]) or lines[i + 1])
            settings.add(Decimal(match[1]) if match else None)
    if not named or settings == {0}:
        return None
    if len(settings) != 1 or None in settings:
        return ""
    return format(settings.pop(), "f")
