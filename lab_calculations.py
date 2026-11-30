"""Read-only calculated laboratory displays from paired source results.

Stored Epic results stay unchanged. The conventional US-unit formula is used
when a common Epic component omits its unit, and that assumption is disclosed.
A date-only pair is accepted only when each required analyte has one
unambiguous result that day. Known collection times must never conflict.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
import re

from labs import canonical, date_parts

ETHANOL_DIVISOR_MG_DL = 4.6
ANION_GAP_FORMULA = "Na - (Cl + serum CO2), potassium excluded, not albumin-corrected"
OSMOLALITY_FORMULA = (f"2 x Na + glucose/18 + BUN/2.8 + ethanol/{ETHANOL_DIVISOR_MG_DL:g} "
                     "(glucose, BUN, ethanol in mg/dL)")
DEFAULT_UNITS = {
    "NA": "mmol/L", "CL": "mmol/L", "CO2": "mmol/L",
    "GLUCOSE": "mg/dL", "BUN": "mg/dL", "ETHANOL": "mg/dL",
    "OSMOLALITY": "mOsm/kg",
}
TOX_COMPONENTS = ("OSMOLALITY", "ACETAMINOPHEN", "SALICYLATE", "ETHANOL")
TOX_TRENDS = frozenset(("OSMOLALITY", "ACETAMINOPHEN", "SALICYLATE"))
TOX_LABELS = {
    "OSMOLALITY": "Serum osmolality", "ACETAMINOPHEN": "Acetaminophen",
    "SALICYLATE": "Salicylate", "ETHANOL": "EtOH",
}
TOX_ALIASES = {
    "OSMOLALITY": "OSMOLALITY", "OSMOL": "OSMOLALITY", "OSMO": "OSMOLALITY",
    "SERUM OSMOLALITY": "OSMOLALITY", "PLASMA OSMOLALITY": "OSMOLALITY",
    "OSMOLALITY SERUM": "OSMOLALITY", "OSMOLALITY, SERUM": "OSMOLALITY",
    "OSMOLALITY PLASMA": "OSMOLALITY", "OSMOLALITY, PLASMA": "OSMOLALITY",
    "OSMOLALITY, SERUM/PLASMA": "OSMOLALITY",
    "ACETAMINOPHEN": "ACETAMINOPHEN", "APAP": "ACETAMINOPHEN",
    "ACETAM": "ACETAMINOPHEN", "ACTMNPHEN": "ACETAMINOPHEN", "TYLENOL": "ACETAMINOPHEN",
    "ACETAMINOPHEN LEVEL": "ACETAMINOPHEN", "ACETAMINOPHEN, SERUM": "ACETAMINOPHEN",
    "ACETAMINOPHEN (TYLENOL)": "ACETAMINOPHEN",
    "ACETAMINOPHEN (TYLENOL) LEVEL": "ACETAMINOPHEN",
    "SALICYLATE": "SALICYLATE", "SALICYLATES": "SALICYLATE",
    "SALICYLATE LEVEL": "SALICYLATE", "SALICYLATES LEVEL": "SALICYLATE",
    "SALICYLIC ACID": "SALICYLATE", "ASPIRIN": "SALICYLATE", "ASA": "SALICYLATE",
    "SALICYLATE, SERUM": "SALICYLATE", "SALICYLATES, SERUM": "SALICYLATE",
    "ETHANOL": "ETHANOL", "ETOH": "ETHANOL", "ALCOHOL": "ETHANOL",
    "ETHANOL LEVEL": "ETHANOL", "ETOH LEVEL": "ETHANOL",
    "ETHYL ALCOHOL": "ETHANOL", "BLOOD ALCOHOL": "ETHANOL",
    "ALCOHOL, ETHYL": "ETHANOL", "ETHANOL, SERUM": "ETHANOL",
    "ETHANOL, PLASMA": "ETHANOL", "ETHANOL, SERUM/PLASMA": "ETHANOL",
}
_TOX_ROW = re.compile(
    r"^(" + "|".join(re.escape(name).replace(r"\ ", r"\s+")
                      for name in sorted(TOX_ALIASES, key=len, reverse=True))
    + r")(?:\s*:\s*|\s+)(.+)$", re.I,
)
_NONRESULT = re.compile(
    r"\b(?:pending|cancelled|canceled|hemolyzed|hemolysed|haemolysed|rejected|"
    r"invalid|clotted|contaminated|unavailable|insufficient|qns|unable|"
    r"not\s+(?:done|performed|available|reported)|see\s+(?:comment|note))\b", re.I,
)
_FLAGS = re.compile(r"\((?:H|L|HH|LL|A|C|CRIT|HIGH|LOW)\)|\*", re.I)
_VALUE = re.compile(r"^\s*(<=|>=|[<>≤≥])?\s*([+-]?(?:\d[\d,]*(?:\.\d*)?|\.\d+))\s*(.*?)\s*$")


def toxicology_component(component: str) -> str:
    return TOX_ALIASES.get(re.sub(r"\s+", " ", str(component).strip()).upper(), "")


def toxicology_row_match(body: str):
    """Recognize status-only rows without swallowing unrelated assays."""
    match = _TOX_ROW.match(body)
    if not match:
        return None
    value = match.group(2).strip()
    # A status must begin the result. A later "Pending" must not turn an
    # unrecognized assay qualifier such as URINE or CALCULATED into a result
    # belonging to the shorter, serum-only alias.
    if _VALUE.match(_FLAGS.sub("", value)) or _NONRESULT.match(value) or re.fullmatch(
            r"(?:negative|not detected|undetectable|none detected|not tested|--?)", value, re.I):
        return match
    return None


def component_key(component: str) -> str:
    return toxicology_component(component) or canonical(component)


def _unit(value: str) -> str:
    return re.sub(r"\s+", "", value).lower().replace("µ", "u").replace("μ", "u").strip("()[]")


@dataclass(frozen=True)
class Measurement:
    value: float
    comparator: str
    unit: str
    assumed: bool


def measurement(row: dict, key: str) -> Measurement | None:
    text = str(row.get("value", ""))
    if _NONRESULT.search(text):
        return None
    match = _VALUE.fullmatch(_FLAGS.sub("", text))
    if not match:
        return None
    value = float(match.group(2).replace(",", ""))
    if not isfinite(value) or value < 0:
        return None
    source_unit = match.group(3).strip() or str(row.get("unit", "")).strip()
    assumed = not source_unit
    unit = source_unit or DEFAULT_UNITS.get(key, "")
    if not unit:
        return None
    return Measurement(value, match.group(1) or "", _unit(unit), assumed)


def normalized_value(item: Measurement, key: str) -> float | None:
    """Convert a result to its formula contribution's conventional unit."""
    unit = item.unit
    if key in {"NA", "CL", "CO2"}:
        return item.value if unit in {"mmol/l", "meq/l"} else None
    if key == "OSMOLALITY":
        return item.value if unit in {"mosm/kg", "mosmol/kg", "mosm/kgh2o", "mosmol/kgh2o", "mosm/l", "mosmol/l"} else None
    if key == "UREA":
        factors = {"mg/dl": 1 / 6.006, "mg/l": 1 / 60.06, "mmol/l": 1.0}
        return item.value * factors[unit] if unit in factors else None
    factors = {"mg/dl": 1.0, "mg/l": 0.1, "g/l": 100.0, "g/dl": 1000.0}
    if unit in factors:
        return item.value * factors[unit]
    if unit == "mmol/l":
        factor = {"GLUCOSE": 18.0, "BUN": 2.8, "ETHANOL": 4.607}.get(key)
        return item.value * factor if factor is not None else None
    return None


def number(value: float) -> str:
    value = round(value, 1)
    if abs(value) < 0.05:
        value = 0.0
    return f"{value:.1f}".rstrip("0").rstrip(".") if value % 1 else str(int(value))


def _source_signature(row: dict) -> tuple:
    date, timed = date_parts(row["date"])
    return date, timed, str(row.get("value", "")).strip(), str(row.get("unit", "")).strip()


def collection_precision(selected: dict[str, dict], source_rows: list[dict]) -> str:
    """Return time/date precision only when the selected values form one pair.

    An exact-time match may coexist with other timed draws that day. A pair
    involving a date-only result requires one unambiguous result per analyte
    across that date, and no conflicting known times.
    """
    if not selected:
        return ""
    try:
        stamps = {key: date_parts(row["date"]) for key, row in selected.items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        return ""
    days = {date.date() for date, _ in stamps.values()}
    if len(days) != 1:
        return ""
    known_times = {date for date, timed in stamps.values() if timed}
    if len(known_times) > 1:
        return ""
    precise = all(timed for _, timed in stamps.values())
    day = next(iter(days))
    for key, selected_row in selected.items():
        candidates = []
        for row in source_rows:
            if not row.get("include", True) or component_key(row.get("component", "")) != key:
                continue
            try:
                date, timed = date_parts(row["date"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if precise:
                if timed and date == stamps[key][0]:
                    candidates.append(row)
            elif date.date() == day:
                candidates.append(row)
        if len({_source_signature(row) for row in candidates}) != 1:
            return ""
        if _source_signature(selected_row) != _source_signature(candidates[0]):
            return ""
    return "time" if precise else "date"


def _matching_rows(anchor: dict, keys: tuple[str, ...], source_rows: list[dict]) -> tuple[dict, str]:
    """Find one sample near an anchor without choosing conflicting values."""
    try:
        anchor_date, anchor_timed = date_parts(anchor["date"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}, ""
    selected = {component_key(anchor["component"]): anchor}
    for key in keys:
        candidates = []
        for row in source_rows:
            if not row.get("include", True) or component_key(row.get("component", "")) != key:
                continue
            try:
                date, timed = date_parts(row["date"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if date.date() == anchor_date.date():
                candidates.append(row)
        exact = [row for row in candidates if anchor_timed and date_parts(row["date"])[1]
                 and date_parts(row["date"])[0] == anchor_date]
        choices = exact or candidates
        if not choices or len({_source_signature(row) for row in choices}) != 1:
            return {}, ""
        selected[key] = choices[0]
    precision = collection_precision(selected, source_rows)
    return (selected, precision) if precision else ({}, "")


def _note(precision: str, assumed: list[str], extra: str = "") -> str:
    parts = []
    if precision == "date":
        parts.append("Date-only pairing")
    if assumed:
        parts.append("US units assumed")
    if extra:
        parts.append(extra)
    return ", ".join(parts)


def anion_gap(rows: dict[str, dict], source_rows: list[dict], allowed: bool = True) -> dict:
    result = {"value": "unavailable", "date": "", "note": "", "formula": ANION_GAP_FORMULA,
              "precision": "", "assumed_units": [], "status": "unavailable"}
    if not allowed or not all(key in rows for key in ("NA", "CL", "CO2")):
        return result
    selected = {key: rows[key] for key in ("NA", "CL", "CO2")}
    precision = collection_precision(selected, source_rows)
    if not precision:
        return result
    values = {}
    assumed = []
    for key, row in selected.items():
        item = measurement(row, key)
        value = normalized_value(item, key) if item else None
        if item is None or item.comparator or value is None:
            return result
        values[key] = value
        if item.assumed:
            assumed.append(key + " " + DEFAULT_UNITS[key])
    result.update(value=number(values["NA"] - values["CL"] - values["CO2"]),
                  date=selected["NA"]["date"], precision=precision,
                  assumed_units=assumed, status="calculated",
                  note=_note(precision, assumed))
    return result


def osmolal_gap(osmolality: dict | None, source_rows: list[dict], allowed: bool = True) -> dict:
    result = {"component": "Osmolal gap", "value": "Unavailable", "date": "", "note": "",
              "formula": OSMOLALITY_FORMULA, "precision": "", "assumed_units": [],
              "status": "unavailable"}
    if not allowed or osmolality is None:
        return result
    # BUN and urea are different mass measurements. Prefer BUN if present,
    # otherwise permit a separately unit-qualified urea measurement.
    nitrogen = "BUN"
    selected, precision = _matching_rows(osmolality, ("NA", "GLUCOSE", nitrogen), source_rows)
    if not selected:
        nitrogen = "UREA"
        selected, precision = _matching_rows(osmolality, ("NA", "GLUCOSE", nitrogen), source_rows)
    if not selected:
        return result
    values, assumed = {}, []
    for key, row in selected.items():
        item = measurement(row, key)
        value = normalized_value(item, key) if item else None
        if item is None or item.comparator or value is None:
            return result
        values[key] = value
        if item.assumed:
            assumed.append(key + " " + DEFAULT_UNITS[key])
    uncorrected = values["OSMOLALITY"] - (2 * values["NA"] + values["GLUCOSE"] / 18
                                         + (values[nitrogen] / 2.8 if nitrogen == "BUN" else values[nitrogen]))
    osm_unit = measurement(osmolality, "OSMOLALITY").unit
    gap_unit = "mOsm/L" if osm_unit in {"mosm/l", "mosmol/l"} else "mOsm/kg"
    ethanol_selected, ethanol_precision = _matching_rows(osmolality, ("NA", "GLUCOSE", nitrogen, "ETHANOL"), source_rows)
    ethanol = measurement(ethanol_selected["ETHANOL"], "ETHANOL") if ethanol_selected else None
    ethanol_value = normalized_value(ethanol, "ETHANOL") if ethanol else None
    result.update(date=osmolality["date"], precision=precision, assumed_units=assumed)
    if ethanol is None or ethanol_value is None:
        result.update(value=number(uncorrected) + " " + gap_unit,
                      component="Osmolal gap (EtOH uncorrected)", status="uncorrected",
                      note=_note(precision, assumed, "No paired quantitative EtOH"))
        return result
    if ethanol.assumed:
        assumed.append("ETHANOL " + DEFAULT_UNITS["ETHANOL"])
    precision = ethanol_precision
    correction = ethanol_value / ETHANOL_DIVISOR_MG_DL
    result.update(precision=precision, assumed_units=assumed)
    if ethanol.comparator in {"<", "<=", "≤"}:
        lower, upper = uncorrected - correction, uncorrected
        result.update(value=number(lower) + " to " + number(upper) + " " + gap_unit,
                      status="interval", note=_note(precision, assumed, "Range reflects EtOH reporting limit"))
    elif ethanol.comparator:
        result.update(value="Unavailable", status="unavailable", note="EtOH above reporting limit")
    else:
        result.update(value=number(uncorrected - correction) + " " + gap_unit,
                      status="calculated", note=_note(precision, assumed))
    return result


def _toxicology_display_row(key: str, candidates: list[dict]) -> dict:
    """Show up to two actual levels without changing the source rows.

    The latest pending or invalid status remains visible. A measured latest
    result can use the preceding measured result for its trend. Match the
    existing older-to-newer lactate presentation, retaining both source dates
    as metadata. Osmolal-gap calculations always use the separate raw rows.
    """
    from lab_windows import measured

    latest = candidates[0]
    result = dict(latest, component=TOX_LABELS[key])

    def actual(row):
        value = _FLAGS.sub("", str(row.get("value", "")))
        # Keep <= and >= intact in the output while accepting those numeric
        # reporting limits through the existing single-value recognizer.
        value = re.sub(r"^(\s*[<>])=", r"\1", value)
        return not _NONRESULT.search(value) and measured(value)

    if key not in TOX_TRENDS or not actual(latest):
        return result
    levels, signatures = [], set()
    for row in candidates:
        if not actual(row):
            continue
        signature = _source_signature(row)
        if signature in signatures:
            continue
        signatures.add(signature)
        levels.append(row)
        if len(levels) == 2:
            break
    if len(levels) == 2:
        older, newer = levels[1], levels[0]
        result["value"] = older["value"] + " -> " + newer["value"]
        result["trend_dates"] = [older["date"], newer["date"]]
    return result


def toxicology_date_text(row: dict, *, compact: bool = False) -> str:
    """Use the newest date for same-day trends, paired dates across days."""
    from labs import short_date

    dates = row.get("trend_dates") or ([row["date"]] if row.get("date") else [])
    if not dates:
        return ""
    if len({date_parts(value)[0].date() for value in dates}) == 1:
        dates = dates[-1:]
    return " -> ".join(short_date(value) if compact else value for value in dates)


def toxicology_card(sheet: dict, rows: list[dict], enabled: bool, allowed: bool = True) -> dict | None:
    if not enabled:
        return None
    from lab_windows import ordered

    selected = {}
    for key in TOX_COMPONENTS:
        candidates = ordered([row for row in rows if row.get("include", True)
                              and toxicology_component(row.get("component", "")) == key]) if allowed else []
        row = candidates[0] if candidates else None
        recorded = any(toxicology_component(item.get("component", "")) == key
                       for item in sheet.get("labs", {}).get("rows", []))
        missing = "Unavailable" if not allowed or recorded else "NOT TESTED"
        selected[key] = (_toxicology_display_row(key, candidates) if row else
                         {"component": TOX_LABELS[key], "value": missing, "date": ""})
    osm_candidates = ordered([row for row in rows if row.get("include", True)
                              and toxicology_component(row.get("component", "")) == "OSMOLALITY"]) if allowed else []
    gap = osmolal_gap(osm_candidates[0] if osm_candidates else None, rows, allowed)
    selected["OSMOLAL_GAP"] = gap
    return {"title": "Toxicology", "kind": "toxicology", "rows": selected,
            "note": gap["note"], "formula": gap["formula"]}
