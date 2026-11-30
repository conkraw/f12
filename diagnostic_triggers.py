"""Shared, read-only diagnostic triggers for the handoff and note generator.

These rules recognize documented diagnoses and diagnostic codes. They do not
write new diagnoses back to the source list. Code-only poisoning matches must
identify poisoning intent rather than an adverse effect or underdosing.

ICD-10-CM references, reviewed 2026-11-30:
https://www.cms.gov/files/document/fy-2027-icd-10-cm-coding-guidelines.pdf
https://www.cms.gov/icd10m/FY2026-fr-v43.1-fullcode-cms/fullcode_cms/P0953.html
https://www.cms.gov/icd10m/FY2026-fr-v43-fullcode-cms/fullcode_cms/P1700.html
"""
from __future__ import annotations

import re


_CODE = re.compile(r"(?<![A-Z0-9])([A-TV-Z][0-9][0-9A-Z](?:\.?[A-Z0-9]{1,4})?)(?![A-Z0-9])", re.I)
_TOX = re.compile(
    r"\b(?:overdos(?:e|es|ed)|toxidromes?|(?:toxic|intentional|accidental) ingestion"
    r"|toxic exposure|toxic effects? of|(?:drug|medication|chemical) toxicit(?:y|ies)"
    r"|(?<!food )poisoning|serotonin syndrome|neuroleptic malignant syndrome"
    r"|(?:alcohol|ethanol|opioid|opiate|benzodiazepine|cannabis|marijuana|cocaine|amphetamine) intoxication)\b",
    re.I,
)
_BRAIN = re.compile(
    r"\b(?:traumatic brain injury|TBI|(?:epi[- ]?dural|extra[- ]?dural|sub[- ]?dural|"
    r"sub[- ]?arachnoid|intra[- ]?parenchymal|intra[- ]?cerebral|intra[- ]?cranial|"
    r"intra[- ]?ventricular|cerebral|cerebellar|brain(?:stem)?)\s+"
    r"(?:h(?:ae|e)morrhages?|h(?:ae|e)matomas?|bleed(?:ing)?s?)"
    r"|cerebral contusions?|(?:brain|cerebral|cerebellar) hemorrhagic contusions?"
    r"|hemorrhagic contusions? (?:of |in )?(?:the )?(?:brain|cerebrum|cerebellum)|EDH|SDH|SAH|ICH|IVH)\b", re.I,
)
_NAT = re.compile(
    r"\b(?:child(?:hood)?\s+(?:(?:physical|sexual|psychological|emotional)\s+)?abuse"
    r"|child\s+(?:neglect|maltreatment|sexual exploitation|forced labor exploitation)"
    r"|non[- ]?accidental\s+(?:trauma|injur(?:y|ies))|NAT"
    r"|abusive head trauma|shaken (?:baby|infant) syndrome"
    r"|inflicted (?:head |brain )?injur(?:y|ies))\b", re.I,
)
_CHILD_ABUSE_STEMS = {"02", "12", "22", "32", "52", "62", "92"}
ELECTROLYTE_IDS = frozenset({
    "hyperkalemia", "hypokalemia", "hypernatremia", "hyponatremia",
    "hypocalcemia", "hypomagnesemia", "hypophosphatemia",
})
_ELECTROLYTE_CODES = {
    "E870": "hypernatremia", "E871": "hyponatremia",
    "E875": "hyperkalemia", "E876": "hypokalemia",
    "E8351": "hypocalcemia", "E8342": "hypomagnesemia",
    # E83.39 is broader than hypophosphatemia. The caller must require low
    # phosphorus or active targeted phosphate replacement before selection.
    "E8339": "hypophosphatemia",
}


def diagnosis_lines(sheet: dict, settings: dict | None = None) -> list[str]:
    """Read only diagnosis fields and preserve explicit family-history scope."""
    fields = sheet.get("fields", {})
    if not isinstance(fields, dict):
        return []
    keys = list(dict.fromkeys(("Diagnoses", (settings or {}).get("diagnoses_destination", "Diagnoses"))))
    lines = []
    for key in keys:
        source = fields.get(key, "")
        if not isinstance(source, str):
            continue
        context = ""
        for raw in source.splitlines():
            if re.fullmatch(r"\s*(?:family|maternal|paternal)\s+(?:history|hx)\s*:?[ ]*|\s*FHx\s*:", raw, re.I):
                context = "Family history: "
                continue
            if re.fullmatch(r"\s*(?:diagnoses|problems|patient|medical history|PMH)\s*:\s*", raw, re.I):
                context = ""
                continue
            for line in re.split(r"[;]|(?<=[.!])\s+(?=[A-Z])|\b(?:but|however)\b", raw):
                line = re.sub(r"^\s*(?:[•*\-]|\d+[.)])\s*", "", line).strip()
                if line and context + line not in lines:
                    lines.append(context + line)
    return lines


def diagnostic_assertion(line: str, match: re.Match) -> str:
    """Retain suspected diagnoses without promoting negation or history."""
    before = re.split(r"\b(?:now|currently|new onset)\b", line[:match.start()], flags=re.I)[-1]
    before = re.sub(r"\b(?:without|no)\s+(?:loss of consciousness|LOC|complications?|open (?:intracranial )?wound)\b", " ", before, flags=re.I)
    after = re.sub(r"^[\s,:()\-]+", "", line[match.end():])
    if re.search(r"\b(?:family\s+(?:history|hx)|maternal|paternal|mother|father|sibling|FHx)\b", before, re.I):
        return "history"
    if (re.search(r"\b(?:no|without|negative for|absence of|denies|denied|ruled out|not consistent with|not diagnosed with)\b", before, re.I)
            or re.match(r"(?:(?:is|was|has been)\s+)?(?:ruled out|excluded|absent|not present|negative)\b", after, re.I)):
        return "negative"
    if (re.search(r"\b(?:history(?: of)?|hx(?: of)?|previous(?:ly)?|prior|resolved|status post|s/p|h/o)\b", before, re.I)
            or re.search(r"\bsequela(?:e)?\b", line, re.I)
            or re.match(r"(?:(?:is|was|has)\s+)?(?:resolved|historical|remote|in the past)\b", after, re.I)):
        return "history"
    if re.search(r"\b(?:at )?risk (?:for|of)\b", before, re.I) or re.match(r"prophylaxis\b", after, re.I):
        return "risk"
    if (re.search(r"\b(?:possible|suspected|concern for|rule[- ]out|r/o|evaluate for|question of|cannot exclude|may have|differential)\b", before, re.I)
            or re.match(r"(?:\?|(?:unlikely|not confirmed|unconfirmed|not ruled out|cannot be ruled out|possible|suspected)\b)", after, re.I)
            or "?" in before or "?" in after[:3]):
        return "uncertain"
    return "positive"


def _code_target(code: str) -> tuple[str, str] | None:
    code = code.upper().replace(".", "")
    if code in _ELECTROLYTE_CODES:
        return _ELECTROLYTE_CODES[code], "positive"
    if code in {"E8721", "E8722"}:
        return "metabolic_acidosis", "positive"
    if code.startswith("T") and len(code) in {6, 7} and code[1:3].isdigit():
        category = int(code[1:3])
        # Character 7 S is sequela, not evidence of an active ingestion.
        encounter = code[6:] or "A"
        intent = code[5] if code[5] != "X" else code[4]
        if 36 <= category <= 65 and encounter in {"A", "D"} and intent in "1234":
            return "toxidrome", "positive"
    if code.startswith(("T74", "T76")):
        stem = code[3:5]
        encounter = code[6:] if len(code) == 7 else ""
        if encounter == "S":
            return None
        if stem in _CHILD_ABUSE_STEMS or code.startswith("T744"):
            return "nat", "uncertain" if code.startswith("T76") else "positive"
    if code.startswith(("I60", "I61", "I62", "P10", "P52")):
        return "tbi", "positive"
    if code.startswith("S06") and not (len(code) == 7 and code.endswith("S")):
        return "tbi", "positive"
    return None


def _brain_location_matches(line: str, match: re.Match) -> bool:
    """Do not turn an explicitly spinal hematoma into a brain-injury plan."""
    definite = r"\b(?:brain|cerebral|cerebellar|intracranial|intra[- ]?parenchymal|intra[- ]?cerebral|TBI)\b"
    if re.search(definite, match.group(), re.I):
        return True
    before, after = line[max(0, match.start() - 45):match.start()], line[match.end():match.end() + 70]
    if re.search(r"\b(?:cranial|intracranial|brain)\s+$", before, re.I):
        return True
    return not re.search(r"\b(?:spinal|spine|cervical|thoracic|lumbar|sacral|cauda equina)\b", before + " " + after, re.I)


def diagnosis_trigger_records(sheet: dict, settings: dict | None = None) -> list[dict]:
    """Return trigger IDs, assertion states and original diagnostic evidence."""
    records = []
    seen = set()
    for line in diagnosis_lines(sheet, settings):
        matches = [(key, match, "positive")
                   for key, pattern in (("toxidrome", _TOX), ("tbi", _BRAIN), ("nat", _NAT))
                   for match in pattern.finditer(line)
                   if key != "tbi" or _brain_location_matches(line, match)]
        for match in _CODE.finditer(line):
            target = _code_target(match[1])
            if target:
                matches.append((target[0], match, target[1]))
        for key, match, code_state in matches:
            assertion_match = match
            if match.re is _CODE:
                # A code commonly follows its full description, including
                # qualifiers such as "without loss of consciousness". Read
                # the assertion around the associated diagnosis, not around
                # those unrelated modifiers at the end of its description.
                descriptions = [item for item_key, item, _ in matches
                                if item_key == key and item.re is not _CODE]
                if descriptions:
                    assertion_match = min(descriptions, key=lambda item: abs(item.start() - match.start()))
            state = diagnostic_assertion(line, assertion_match)
            if code_state == "uncertain" and state == "positive":
                state = "uncertain"
            # A written suspected qualifier after the diagnosis or its code
            # must remain visible even when punctuation separates it.
            if key == "nat" and state == "positive" and re.search(r"\bsuspected\b", line, re.I):
                state = "uncertain"
            item = (key, state, line)
            if item not in seen:
                records.append({"id": key, "state": state, "line": line})
                seen.add(item)
    return records


def toxidrome_evidence(sheet: dict, settings: dict | None = None) -> list[str]:
    """Current overdose/toxicology evidence shared by both output paths."""
    records = [row for row in diagnosis_trigger_records(sheet, settings) if row["id"] == "toxidrome"]
    if any(row["state"] == "negative" for row in records):
        return []
    return list(dict.fromkeys(row["line"] for row in records if row["state"] in {"positive", "uncertain"}))
