"""Shared evidence gate for active electrolyte problems and note suggestions.

The imported diagnosis list is never changed. Renderers may use the recognized
diagnostic IDs to suppress unsupported standalone active electrolyte problems.
Reference flags, configured limits and current-order selection are the same as
the note generator uses.
"""
from __future__ import annotations

import re

from diagnostic_triggers import ELECTROLYTE_IDS, diagnostic_assertion, diagnosis_trigger_records
from note_findings import clinical_note_candidates
from note_medication_rules import medication_note_candidates
from note_medications import build_note_medications


_PATTERNS = {
    "hyperkalemia": r"hyperkal(?:ae|e)mia",
    "hypokalemia": r"hypokal(?:ae|e)mia",
    "hypernatremia": r"hypernatr(?:ae|e)mia",
    "hyponatremia": r"hyponatr(?:ae|e)mia",
    "hypocalcemia": r"hypocalc(?:ae|e)mia",
    "hypomagnesemia": r"hypomagnes(?:ae|e)mia",
    "hypophosphatemia": r"hypophosphat(?:ae|e)mia",
}
_CATALOG = tuple({"id": key, "label": key.capitalize(), "phrase": "ACKZ" + key.upper()}
                 for key in _PATTERNS)


def electrolyte_diagnosis_ids(text: str) -> set[str]:
    """Recognize current electrolyte diagnoses in text or ICD-10 codes."""
    if not isinstance(text, str):
        return set()
    ids = {row["id"] for row in diagnosis_trigger_records({"fields": {"Diagnoses": text}})
           if row["id"] in ELECTROLYTE_IDS and row["state"] in {"positive", "uncertain"}}
    for key, pattern in _PATTERNS.items():
        for match in re.finditer(r"\b(?:" + pattern + r")\b", text, re.I):
            if diagnostic_assertion(text, match) in {"positive", "uncertain"}:
                ids.add(key)
    return ids


def electrolyte_supported_ids(sheet: dict, medications: dict | None = None, *,
                              medication_candidates: list[dict] | None = None,
                              finding_candidates: list[dict] | None = None) -> set[str]:
    """IDs supported by corresponding current lab abnormality or treatment.

    Optional candidates let the note generator reuse work it already performed.
    Ordinary potassium-containing maintenance fluids and routine TPN do not
    qualify as targeted replacement. A normalized lab remains supported while
    relevant supplementation continues.
    """
    if medications is None:
        medications = build_note_medications(sheet)
    if medication_candidates is None:
        medication_candidates = medication_note_candidates(medications, support={"kind": "unknown"}, catalog=_CATALOG)
    if finding_candidates is None:
        finding_candidates = clinical_note_candidates(sheet, medications=medications)["candidates"]
    return {row["id"] for row in medication_candidates + finding_candidates
            if row["id"] in ELECTROLYTE_IDS}


def filtered_electrolyte_diagnoses(sheet: dict, text: str) -> str:
    """Filter unsupported standalone active electrolyte lines for display only.

    Never edit the stored source or remove pieces of a mixed diagnosis/narrative
    line. A line containing both supported and unsupported electrolyte problems
    is retained intact for clinician review.
    """
    if not isinstance(text, str) or not text.strip():
        return text
    if not any(electrolyte_diagnosis_ids(line) for line in text.splitlines()):
        return text
    supported = electrolyte_supported_ids(sheet)
    kept = []
    for line in text.splitlines():
        ids = electrolyte_diagnosis_ids(line)
        if not ids or ids & supported:
            kept.append(line)
            continue
        remaining = re.sub(r"^\s*(?:[•*\-]|\d+[.)])\s*", "", line)
        for key in ids:
            remaining = re.sub(r"\b(?:" + _PATTERNS[key] + r")\b", " ", remaining, flags=re.I)
        remaining = re.sub(
            r"(?<![A-Z0-9])[A-TV-Z][0-9][0-9A-Z](?:\.?[A-Z0-9]{1,4})?(?![A-Z0-9])",
            lambda match: " " if electrolyte_diagnosis_ids(match.group()) <= ids and electrolyte_diagnosis_ids(match.group()) else match.group(),
            remaining, flags=re.I,
        )
        remaining = re.sub(r"\b(?:ICD[- ]?10(?:[- ]CM)?|diagnosis|code|acute|chronic|mild|moderate|severe|persistent|recurrent|and)\b", " ", remaining, flags=re.I)
        # Punctuation left around an isolated diagnosis/code is harmless.
        # Any remaining letters or digits denote content we must preserve.
        if re.search(r"[\w]", remaining):
            kept.append(line)
    return "\n".join(kept)
