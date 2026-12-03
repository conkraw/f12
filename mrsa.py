"""Display the newest MRSADNA or MRSANPADM screening result in demographics.

Use a concise Not Detected label for clear negative screening results.
Keep other source wording and every collection date intact. The result and
date appear together on their own line below the MRSA Screen heading.
The laboratory rows remain the sole stored source, so existing archives need
no migration and successful G-block replacements clear an absent screen.
"""
from __future__ import annotations

from datetime import datetime
import re

from labs import canonical, MRSA_COMPONENTS
from lab_windows import clock, eligible_time, ordered


NEGATIVE_SCREEN = re.compile(
    r"(?:"
    r"(?:(?:MRSA(?:\s+DNA)?|MRSADNA|MRSANPADM)\s*:?\s*)?"
    r"(?:not\s+detected|negative)"
    r"|no\s+MRSA\s+(?:detected|isolated)"
    r")\.?",
    re.I,
)


def mrsa_screen_text(sheet: dict, as_of: datetime | None = None) -> str:
    """Compare both codes by lab date/time, independent of code or paste order."""
    if "g" in sheet.get("import_warnings", {}):
        return ""
    now = clock(as_of)
    rows = [row for row in sheet.get("labs", {}).get("rows", [])
            if row.get("include") and canonical(row.get("component", "")) in MRSA_COMPONENTS
            and eligible_time(row, now)]
    results = ordered(rows)
    if not results:
        # An excluded/future result is not evidence that screening never
        # happened. Reserve this label for an absent source test.
        has_screen = any(canonical(row.get("component", "")) in MRSA_COMPONENTS
                         for row in sheet.get("labs", {}).get("rows", []))
        return "" if has_screen else "MRSA Screen: NOT TESTED"
    latest = results[0]
    value = latest["value"].strip()
    if NEGATIVE_SCREEN.fullmatch(value):
        value = "Not Detected"
    return "MRSA Screen:\n" + value + " [" + latest["date"] + "]"
