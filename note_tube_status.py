"""Read current structured feeding access for the supplied note phrases.

An included device or an explicit feeding route can establish tube status.
Formula, rate, medication routes and prior snapshots do not establish a new
route. This helper never changes the nursing handoff or its saved schema.
"""
from __future__ import annotations

import re

from devices import devices_for_output, insertion_date, validate_devices
from diet import diet_for_output, validate_diet
from feeds import feeding_method, feeds_for_output, validate_feeds
from lab_windows import clock, date_parts


_IDS = {
    "GT": "gastrostomy_dependence", "PEG": "gastrostomy_dependence",
    "GJ": "gastrojejunostomy_dependence", "PEG-J": "gastrojejunostomy_dependence",
}
_FAILED_ACTIONS = {
    "not_updated", "not_imported", "nothing_changed", "previous_retained",
    "section_boundary", "devices_hidden", "neuro_devices_hidden",
    "feeds_hidden", "diet_hidden",
}
_NONCURRENT = re.compile(
    r"\b(?:removed|discontinued|dislodged|absent|cancelled|canceled|held|stopped|paused|"
    r"historical|history|previous(?:ly)?|prior|resolved|planned|planning|proposed|"
    r"possible|suspected|awaiting|pending\s+(?:placement|insertion)|"
    r"to\s+be\s+(?:placed|inserted)|"
    r"not\s+(?:(?:currently|now)\s+)?(?:in\s+place|present|in\s+use)|"
    r"no\s+longer\s+(?:in\s+place|present|in\s+use))\b", re.I,
)
_NEGATIVE_TUBE = re.compile(
    r"\b(?:no|without|not)\s+(?:(?:current|present)\s+)?"
    r"(?:gastrostomy|gastrojejunostomy|gastrojejunal|PEG(?:-J)?|G[- /]?J|G[- ]?tube|GT)\b",
    re.I,
)
_START = re.compile(r"\[START\s+ON\s+([^\]]+)\]", re.I)


def _source_failed(sheet: dict, *sections: str) -> bool:
    warnings = sheet.get("import_warnings", {})
    if not isinstance(warnings, dict):
        return True
    for section in sections:
        flags = warnings.get(section, [])
        if not isinstance(flags, list):
            return True
        for flag in flags:
            if not isinstance(flag, dict):
                return True
            if (flag.get("action") in _FAILED_ACTIONS
                    or flag.get("code") in {"section_boundary", "section_parse_failed"}):
                return True
    return False


def _current_text(text: str, now) -> bool:
    # A positive status such as "not removed" must not become a removal event.
    value = re.sub(r"\bnot\s+(?:removed|discontinued|dislodged)\b", "", text, flags=re.I)
    if _NONCURRENT.search(value) or _NEGATIVE_TUBE.search(value):
        return False
    for match in _START.finditer(value):
        try:
            when, timed = date_parts(match[1])
        except (TypeError, ValueError):
            return False
        if when.date() > now.date() or (timed and when > now.replace(tzinfo=None)):
            return False
    return True


def _route_id(method: str, label: str = "") -> str | None:
    """Known structured methods remain authoritative over ambiguous labels."""
    candidate = _IDS.get(method)
    if candidate is None:
        return None
    named_method = feeding_method(label) if label else "UNK"
    # An edited method that contradicts an explicitly named device needs review.
    return None if named_method != "UNK" and _IDS.get(named_method) != candidate else candidate


def nursing_tube_records(sheet: dict) -> list[dict]:
    """Return positive diagnosis records from current nursing tube evidence.

    The note generator owns diagnosis review and phrase selection. In
    particular, distinct GT and NJ/J records never manufacture a GJ device.
    A combined GJ gastric-port label supplies only the GJ record.
    """
    if not isinstance(sheet, dict):
        return []
    now = clock()
    records = []
    seen = set()

    def add(key: str | None, line: str) -> None:
        if key is not None and (key, line) not in seen:
            records.append({"id": key, "state": "positive", "line": line})
            seen.add((key, line))

    for section in ("u", "v"):
        if _source_failed(sheet, section):
            continue
        try:
            data = devices_for_output(sheet, section)
            validate_devices(data, section)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        for row in (data or {}).get("rows", []):
            if not row["include"] or row["removed"] or row["kind"] != "Feeding tube":
                continue
            label, status = row["label"], row["status"]
            if (not _current_text(label + " " + status, now)
                    or re.fullmatch(r"(?:no|none)[.]?", status, re.I)):
                continue
            inserted = insertion_date(row["date"])
            if inserted is not None and inserted > now.date():
                continue
            add(_route_id(feeding_method(label)), "Current included feeding device: " + label)

    diet = None
    if not _source_failed(sheet, "x", "ab"):
        try:
            diet = diet_for_output(sheet)
            validate_diet(diet)
        except (KeyError, TypeError, ValueError, AttributeError):
            diet = None
    for row in (diet or {}).get("enteral", []):
        if not row["include"] or row["status"] != "active":
            continue
        # Source comments can discuss prior formulas. Only the order header and
        # explicit route supply current-status evidence for this purpose.
        header = row["source"].split("|", 1)[0]
        if not _current_text(header + " " + row["route"], now):
            continue
        add(_route_id(row["method"], row["route"]),
            "Current enteral feeding route: " + (row["route"] or row["method"]))

    if _source_failed(sheet, "t"):
        return records
    # Do not bypass a failed detailed dietary update through its older T data.
    raw_diet = sheet.get("diet")
    if isinstance(raw_diet, dict) and "enteral" in raw_diet and diet is None:
        return records
    try:
        feeds = feeds_for_output(sheet)
        validate_feeds(feeds)
    except (KeyError, TypeError, ValueError, AttributeError):
        return records
    rows = (feeds or {}).get("rows", [])
    if isinstance(diet, dict) and "recorded_feed_ids" in diet:
        current_ids = set(diet["recorded_feed_ids"])
        rows = [row for row in rows if row["id"] in current_ids]
    for row in rows:
        if not row["include"] or not _current_text(row["device"], now):
            continue
        detail = row["method"] + (" (" + row["device"] + ")" if row["device"] else "")
        add(_route_id(row["method"], row["device"]), "Current recorded feeding method: " + detail)
    return records
