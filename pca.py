"""Recorded morphine and hydromorphone PCA settings from the AH footer.

Only explicit PCA settings are retained. A syringe concentration, an ordinary
opioid dose, and an infusion administration rate never supply a missing setting.
Settings belong to one active AH medication title and one included B PCA row.
"""
from __future__ import annotations

from decimal import Decimal
import re


DRUGS = ("morphine", "hydromorphone")
SETTING_LABELS = (
    ("dose", "Dose"),
    ("lockout_interval", "Lockout Interval"),
    ("basal_rate", "Basal Rate"),
)
UNKNOWN = "UNK"
_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_CONTEXT = re.compile(
    r"^(?:\[(?:held by provider|discontinued|START\s+ON\s+[^\]\r\n]+)\]"
    r"|followed\s+by\s*:?|and\s*:|or\s*:)\s*", re.I)
_INACTIVE = re.compile(
    r"\b(?:discontinued|cancelled|canceled|completed|held|on\s+hold)\b"
    r"|\[START\s+ON\b", re.I)
_SEPARATE_BOLUS = re.compile(
    r"\b(?:clinician|nurse|provider)\s+(?:administered\s+)?bolus\b"
    r"|\bloading\s+dose\b|\brescue\s+(?:dose|bolus)\b", re.I)
_HEADING = re.compile(r"^(morphine|hydromorphone)\s+PCA\s*:\s*$", re.I)
_FIELD = re.compile(
    r"^(?P<label>Patient\s+Bolus\s+Dose\s*\(\s*mg\s*\)"
    r"|Lockout\s+Interval\s*\(\s*min\s*\)"
    r"|Basal\s+Rate\s*\(\s*mg\s*/\s*hr\s*\))"
    r"\s+(?P<drug>morphine|hydromorphone)\s*:\s*(?P<value>.*)$", re.I)
_VALUE_PATTERNS = {
    "dose": re.compile(rf"^(?P<number>{_NUMBER})(?:\s*(?:mg|milligrams?))?$", re.I),
    "lockout_interval": re.compile(
        rf"^(?P<number>{_NUMBER})(?:\s*(?:min|mins|minutes?))?$", re.I),
    "basal_rate": re.compile(
        rf"^(?P<number>{_NUMBER})(?:\s*(?:mg\s*/\s*(?:hr|hrs|h|hours?)"
        r"|milligrams?\s+per\s+hour))?$", re.I),
}
_UNITS = {"dose": "mg", "lockout_interval": "min", "basal_rate": "mg/hr"}


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u00a0", " ")).strip()


def _title_key(value: str) -> str:
    """Ignore known connector/status labels, preserving the full formulation."""
    value = _clean(value)
    while value:
        stripped = _CONTEXT.sub("", value, count=1)
        if stripped == value:
            break
        value = stripped.strip()
    return value.casefold()


def pca_drug(name: str) -> str:
    """Recognize these two named PCA products, not a separate clinician bolus."""
    if not isinstance(name, str):
        return ""
    name = _title_key(name)
    if not re.search(r"\bpca\b", name) or _SEPARATE_BOLUS.search(name):
        return ""
    match = re.match(r"^(morphine|hydromorphone)\b", name)
    if not match:
        return ""
    drug = match[1]
    other = DRUGS[1] if drug == DRUGS[0] else DRUGS[0]
    return "" if re.search(rf"\b{other}\b", name) else drug


def current_pca_title(name: str) -> bool:
    return bool(pca_drug(name)) and not _INACTIVE.search(name)


def pca_heading(text: str) -> str:
    match = _HEADING.fullmatch(_clean(text))
    return match[1].casefold() if match else ""


def _normalized_setting(key: str, value: str) -> str:
    """Normalize only explicit unit spelling, without dose conversions."""
    if not isinstance(value, str) or len(value) > 100:
        return UNKNOWN
    match = _VALUE_PATTERNS[key].fullmatch(_clean(value))
    if not match:
        return UNKNOWN
    return match["number"] + " " + _UNITS[key]


def _value_key(value: str) -> tuple:
    if value == UNKNOWN:
        return (UNKNOWN,)
    number, unit = value.split(" ", 1)
    return (Decimal(number), unit)


def parse_pca_tail(lines: list[str]) -> dict[str, dict[str, str]] | None:
    """Read a terminal, explicitly labelled settings block.

    Returning None means that these lines also contain non-PCA content, so the
    active-orders reader must continue its ordinary processing. Empty headings
    do not create settings. Repeated sections have no established chronology.
    """
    sections: dict[str, list[dict[str, list[str]]]] = {}
    current = None
    drug = ""
    for raw in lines:
        text = _clean(raw)
        if not text:
            continue
        heading = pca_heading(text)
        if heading and not raw[:1].isspace():
            drug = heading
            current = {}
            sections.setdefault(drug, []).append(current)
            continue
        match = _FIELD.fullmatch(text)
        if current is None or match is None:
            return None
        label = match["label"].casefold()
        key = ("dose" if label.startswith("patient") else
               "lockout_interval" if label.startswith("lockout") else "basal_rate")
        value = (_normalized_setting(key, match["value"])
                 if match["drug"].casefold() == drug else UNKNOWN)
        current.setdefault(key, []).append(value)
    result = {}
    for drug, records in sections.items():
        if not any(records):
            continue
        values = {}
        for key, _ in SETTING_LABELS:
            candidates = records[0].get(key, []) if len(records) == 1 else []
            values[key] = (candidates[0] if candidates and len({_value_key(v) for v in candidates}) == 1
                           else UNKNOWN)
        result[drug] = values
    return result


def bind_pca_settings(settings: dict, orders: dict[str, list[str]]) -> list[dict]:
    """Bind a footer only when its drug has one current AH PCA order."""
    result = []
    for drug in DRUGS:
        names = orders.get(drug, [])
        if drug in settings and len(names) == 1:
            result.append({"drug": drug, "order_name": names[0], **settings[drug]})
    return result


def validate_pca_settings(data: list[dict]) -> None:
    if not isinstance(data, list) or len(data) > len(DRUGS):
        raise ValueError("The PCA settings list is invalid.")
    seen = set()
    fields = {"drug", "order_name", *(key for key, _ in SETTING_LABELS)}
    for row in data:
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError("A PCA settings record has an invalid structure.")
        drug, name = row["drug"], row["order_name"]
        if not isinstance(drug, str) or drug not in DRUGS or drug in seen:
            raise ValueError("A PCA settings drug is invalid or duplicated.")
        seen.add(drug)
        if (not isinstance(name, str) or not name.strip() or len(name) > 4000
                or re.search(r"[\x00-\x1f\x7f]", name)
                or pca_drug(name) != drug or not current_pca_title(name)):
            raise ValueError("A PCA settings order title is invalid.")
        for key, _ in SETTING_LABELS:
            value = row[key]
            if not isinstance(value, str) or (value != UNKNOWN and _normalized_setting(key, value) != value):
                raise ValueError("A PCA setting is invalid.")


def pca_display_lines(row: dict, sheet: dict | None = None) -> list[str]:
    """Return exactly three setting lines, using UNK when source linkage fails.

    Renderers retain the existing custom-text override before using these lines.
    Display-copy metadata is ignored. The original stored title and identifier
    bind the row, and duplicate included PCA orders are never resolved by dose.
    """
    if not isinstance(row, dict):
        return []
    drug = pca_drug(row.get("name", ""))
    if not drug:
        return []
    values = {key: UNKNOWN for key, _ in SETTING_LABELS}

    def lines() -> list[str]:
        return [label + ": " + values[key] for key, label in SETTING_LABELS]

    if not isinstance(sheet, dict) or not current_pca_title(row["name"]):
        return lines()
    warnings = sheet.get("import_warnings", {})
    if not isinstance(warnings, dict) or "ah" in warnings or "b" in warnings:
        return lines()
    from active_orders import _visible_active_orders
    from medications import visible
    data = _visible_active_orders(sheet)
    medications = sheet.get("medications")
    if data is None or not isinstance(medications, list):
        return lines()
    try:
        candidates = [item for item in medications if isinstance(item, dict)
                      and pca_drug(item.get("name", "")) == drug
                      and current_pca_title(item["name"]) and visible(item)]
        if len(candidates) != 1 or not visible(row):
            return lines()
    except (KeyError, TypeError, ValueError):
        return lines()
    candidate = candidates[0]
    if (_title_key(candidate["name"]) != _title_key(row["name"])
            or (candidate.get("id") is not None and candidate.get("id") != row.get("id"))):
        return lines()
    record = next((item for item in data.get("pca_settings", []) if item["drug"] == drug), None)
    if record is None or _title_key(record["order_name"]) != _title_key(candidate["name"]):
        return lines()
    values.update({key: record[key] for key, _ in SETTING_LABELS})
    return lines()
