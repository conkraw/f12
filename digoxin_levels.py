"""Display the last measured digoxin level beneath an active digoxin order.

Source values, units, flags and collection dates remain unchanged. There is
no recency or admission cutoff for this explicitly dated last-checked result.
"""
from __future__ import annotations

from datetime import datetime
import re

from aed_levels import _not_future
from lab_windows import clock, ordered
from labs import canonical, is_numeric_level
from medications import match_name


_DRUG = re.compile(r"^(?:digoxin|lanoxin|digox)(?=$|[\s(,])", re.I)
_ANTIDOTE_OR_TEST = re.compile(r"\b(?:immune|fab|antibody|antibodies|level|assay)\b", re.I)
_INVALID_RESULT = re.compile(
    r"\b(?:pending|cancelled|canceled|hemolyzed|haemolysed|hemolysed|haemolyzed|"
    r"rejected|invalid|clotted|contaminated|not done|not available|not reported|"
    r"not performed|unable|error)\b", re.I,
)


def latest_digoxin_level(sheet: dict | None, as_of: datetime | None = None) -> dict | None:
    """Return the latest included actual result, retaining its source date.

    A pending or rejected newer specimen is not a measured level and does not
    replace the last actual result. Future and excluded rows are not used.
    """
    if not sheet or 'g' in sheet.get('import_warnings', {}):
        return None
    now = clock(as_of)
    candidates = []
    for row in sheet.get('labs', {}).get('rows', []):
        if not row.get('include') or canonical(row.get('component', '')) != 'DIGOXIN':
            continue
        value = row.get('value', '')
        if (not isinstance(value, str) or not is_numeric_level(value)
                or _INVALID_RESULT.search(value)
                or re.match(r'^[<>≤≥]?\s*-', value.strip())
                or not _not_future(row, now)):
            continue
        candidates.append(row)
    rows = ordered(candidates)
    return rows[0] if rows else None


def digoxin_anchor(sheet: dict | None, as_of: datetime | None = None) -> str:
    """Find one included, visible, active digoxin order to carry the level."""
    if not sheet or 'b' in sheet.get('import_warnings', {}):
        return ''
    from fen_gi import effective_section
    from problem_review import _medication_active

    now = clock(as_of)
    for row in sheet.get('medications', []):
        name = match_name(row.get('name', ''))
        if (_DRUG.match(name) and not _ANTIDOTE_OR_TEST.search(name)
                and _medication_active(row, now) and effective_section(row) != 'Labs'):
            return row['id']
    return ''


def digoxin_summary(sheet: dict | None, as_of: datetime | None = None) -> str:
    """Show a dated level only when an active digoxin order is displayed."""
    now = clock(as_of)
    if not digoxin_anchor(sheet, now):
        return ''
    row = latest_digoxin_level(sheet, now)
    if not row:
        return ''
    return 'Digoxin level: ' + row['value'] + ' [' + row['date'] + ']'
