"""Read-only safety lists from the current included U/V device inventory.

No diagnoses, medications, orders, or assessment prose establish a device here.
Line days follow the existing Eastern calendar convention, with insertion as
Day 1. Missing or future insertion dates stay unknown.
"""
from __future__ import annotations

from datetime import datetime
import re

from batching import room_order
from devices import devices_for_output, _output_kind, insertion_date, line_day_number
from lab_windows import clock


_FOLEY_LABEL = re.compile(r"^(?:foley|(?:indwelling\s+)?(?:urethral|urinary)\s+catheter)\b", re.I)
_NON_FOLEY = re.compile(
    r"\b(?:supra[- ]?pubic|external|condom|intermittent|"
    r"straight(?![- ]tip\b)|in[- ]*(?:and|&)[- ]*out|in\s*/\s*out)\b", re.I,
)
_CVC_PREFIX = re.compile(r"^(?:CVC|CVL|Central\s+(?:Venous\s+)?(?:Line|Catheter))\b", re.I)
_PICC_PREFIX = re.compile(r"^(?:PICC|Peripherally\s+inserted\s+central\s+catheter)\b", re.I)


def _normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


def _foley(row: dict, kind: str) -> bool:
    label = _normalized(row["label"])
    if kind not in ("Urinary catheter", "Other") or _NON_FOLEY.search(label):
        return False
    return kind == "Urinary catheter" or bool(_FOLEY_LABEL.search(label))


def _line_identity(row: dict, kind: str) -> tuple[str, ...]:
    """Consolidate repeated documented identities without merging other lines.

    Independent U/V imports assign different row IDs. Match their documented
    type, label, date, size, and secured details instead. Common type aliases
    and equivalent complete date formats are the only normalized differences.
    """
    label = " ".join(row["label"].split())
    label = (_PICC_PREFIX if kind == "PICC" else _CVC_PREFIX).sub(kind, label, count=1)
    inserted = insertion_date(row.get("date", ""))
    date = inserted.isoformat() if inserted is not None else row.get("date", "")
    return (kind,) + tuple(_normalized(value) for value in (
        label, date, row.get("size", ""), row.get("secured", ""),
    ))


def patient_safety_rows(sheets: list[dict], as_of: datetime | None = None) -> dict:
    """Return current Foley rooms, distinct central lines, and unavailable rooms.

    ``Days`` is an integer or None. The caller supplies any display text for
    unknown dates. ``Alert`` is ``!`` starting on Day 10. Only a hidden-device
    import failure marks a room unavailable. A valid other device section can
    still contribute findings for that room. Input handoffs are never changed.
    """
    now = clock(as_of)
    foley_rooms = set()
    unavailable_rooms = set()
    central_lines = {}
    for sheet in sheets:
        room = sheet["room"]
        for section, hidden_action in (("u", "devices_hidden"), ("v", "neuro_devices_hidden")):
            warnings = sheet.get("import_warnings", {}).get(section, [])
            if any(item.get("action") == hidden_action for item in warnings):
                unavailable_rooms.add(room)
            data = devices_for_output(sheet, section)
            for row in (data or {}).get("rows", []):
                if not row.get("include", False) or row.get("removed", False):
                    continue
                kind = _output_kind(row)
                if _foley(row, kind):
                    foley_rooms.add(room)
                if kind not in ("CVC", "PICC"):
                    continue
                identity = (room, _line_identity(row, kind))
                if identity in central_lines:
                    continue
                day = line_day_number(row.get("date", ""), now)
                central_lines[identity] = {
                    "Room": room,
                    "Line": row["label"].strip(),
                    "Days": day,
                    "Alert": "!" if day is not None and day >= 10 else "",
                }
    return {
        "foley": [{"Room": room} for room in sorted(foley_rooms, key=room_order)],
        "cvc": sorted(central_lines.values(), key=lambda row: room_order(row["Room"])),
        "unavailable_rooms": sorted(unavailable_rooms, key=room_order),
    }
