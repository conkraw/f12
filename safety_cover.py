"""PICU face-page cells from the same handoffs selected for printing.

Recorded age, saved diagnoses, included U/V devices and saved CAPD data contribute.
Retained removed ETT size is available only when no current airway is listed.
A dash means no device is listed, not a confirmed absence. The saved device
shape cannot distinguish an empty import from a never-imported section.
The Y block stores one imported CAPD total without an assessment timestamp.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re

from active_orders import capd_order_status, INACTIVE_TITLE, validate_active_orders, _visible_active_orders
from anthropometrics import _age_for_math, clean_field
from capd import has_current_capd, score_text
from demographics import validate_dosing_weight
from devices import devices_for_output, _output_kind, insertion_date, line_day_number
from face_page_respiratory import face_respiratory
from face_page_screening import face_screening
from lab_windows import clock
from medications import visible
from note_medications import _contexts, _status
from patient_safety import _foley, _line_identity
from recurring_orders import classify_order, normalized, recurring_frequency, selected_orders
from noninvasive import validate_noninvasive
from ventilation import mode_rule, validate_ventilation


CENTRAL_ALERT_DAY = 10
CAPD_ALERT_SCORE = 9
COVER_COLUMNS = (
    ("room", "Room"),
    ("age", "Age"),
    ("dosing_weight", "Med Dosing Weight"),
    ("respiratory_support", "Resp support"),
    ("peep", "PEEP"),
    ("fio2", "FiO2"),
    ("airway_size", "Airway"),
    ("central_line", "CVL / Day"),
    ("foley_days", "Foley Day"),
    ("capd", "CAPD Order/Score"),
    ("mrsa_screen", "MRSA"),
    ("rvp", "RVP"),
    ("pt_ot", "PT/OT"),
    ("ppi", "PPI"),
    ("labs", "Labs"),
    ("daily_cxr", "Daily CXR"),
)
COVER_LEGEND = (
    "! = CVL day >=10 or CAPD >=9. Day of insertion = Day 1. - = not recorded or not applicable. ? = unknown. PT/OT = orders. PEEP in cm H2O for PRVC, VC and PC.",
    "HFNC = L/min. NAVA: level, P = PEEP, E = EPAP. Airway/FiO2/MRSA/RVP = last reported. PPI and Labs show active orders found in the handoff. No includes missing order data.",
)
_PPI_NAME = re.compile(
    r"^(?:omeprazole|esomeprazole|lansoprazole|dexlansoprazole|pantoprazole|rabeprazole"
    r"|Prilosec|Nexium|Prevacid|Dexilant|Protonix|AcipHex|Zegerid)\b", re.I,
)
_AGE_COMPONENT = re.compile(r"(\d+(?:\.\d+)?)\s*(years?|yrs?|y|months?|mos?|m|weeks?|wks?|w|days?|d)(?![a-z])", re.I)
_DIAGNOSIS_ITEM = re.compile(r"^\s*(?:\d+[.)]\s+|[\u2022\-]\s+)")
_DIAGNOSIS_HEADING = re.compile(r"^Diagnos(?:is|es)\s*:\s*$", re.I)
_PRIMARY_PREFIX = re.compile(r"^(?:Primary|Principal)(?:\s+(?:diagnosis|problem|dx))?\s*:\s*(.*)$", re.I)
_PRIMARY_SUFFIX = re.compile(r"\s*\((?:Primary|Principal)(?:\s+(?:diagnosis|problem|dx))?\)\s*$", re.I)
_CHEST_XRAY_PREFIX = re.compile(
    r"^(?:(?:xr|xray|x-ray|radiograph(?:y)?(?:\s+of)?)\s+chest\b|chest\s+x-?ray\b|cxr\b)", re.I,
)
_CENTRAL_PREFIX = re.compile(r"^(?:CVC|CVL|Central\s+(?:Venous\s+)?(?:Line|Catheter))\b\s*", re.I)
_FOLEY_PREFIX = re.compile(r"^(?:foley|(?:indwelling\s+)?(?:urethral|urinary)\s+catheter)\b", re.I)
_SUPPORT_LABELS = {"HFNC": "HFNC", "BiPAP": "BiPAP", "CPAP": "CPAP",
                   "AVAPS NIV": "AVAPS NIV", "NAVA NIV": "NAVA NIV", "Nasal cannula": "NC"}
_AIRWAY_SIZE = r"(?P<size>\d+(?:\.\d+)?)(?:\s*(?P<unit>mm))?"
_EXACT_AIRWAY_SIZE = re.compile(r"^" + _AIRWAY_SIZE + r"$", re.I)
_TRACH_PREFIX = re.compile(r"^(?:Trach|Tracheostomy(?:\s+Tube)?|Surgical\s+Airway)\b\s*", re.I)
_NAMED_TRACH_SIZE = re.compile(r"\b(?:size|internal\s+diameter|ID)\s*[:=]?\s*" + _AIRWAY_SIZE + r"(?![\w.])", re.I)
_TRACH_NOMINAL_SIZE = re.compile(
    r"^(?:(?:Bivona|Shiley)\s+)?(?:(?:Cuffed|Uncuffed|TTS|Flextend)\s+)*"
    + _AIRWAY_SIZE + r"(?:\s+(?:Cuffed|Uncuffed))?$", re.I,
)


def _med_dosing_weight(sheet: dict) -> str:
    """Use only the recorded medication dosing weight with its original unit."""
    value = sheet.get("dosing_weight", "")
    if not value or "i" in (sheet.get("import_warnings") or {}):
        return "-"
    try:
        validate_dosing_weight(value)
    except ValueError:
        return "-"
    return value.strip()


def _has_ppi(sheet: dict, instant: datetime) -> bool:
    # GI prophylaxis also contains non-PPIs. Check the actual medication,
    # including recognized brands that have not yet been assigned a group.
    if "b" in (sheet.get("import_warnings") or {}):
        return False
    for row in sheet.get("medications", []):
        if not visible(row):
            continue
        name, qualifiers = _contexts(row["name"])
        if (_PPI_NAME.match(name) and not INACTIVE_TITLE.search(name)
                and _status(row, qualifiers, instant)[0] == "active"):
            return True
    return False


def _has_lab_orders(sheet: dict) -> bool:
    """Use the current Lab Schedule source, independently of historical results."""
    data = _visible_active_orders(sheet)
    return data is not None and any(
        row["category"] == "lab" and not INACTIVE_TITLE.search(row["name"])
        for row in data["rows"]
    )


def _recorded_age(sheet: dict) -> str:
    """Shorten recorded age units without calculating or advancing an age."""
    attributes = sheet.get("anthropometrics") or {}
    value = attributes.get("age", "") if isinstance(attributes, dict) else None
    if not isinstance(value, str):
        return "Unknown"
    try:
        value = clean_field("age", value)
    except ValueError:
        return "Unknown"
    if not value:
        return "-"
    units = {"y": "y", "m": "mo", "w": "wk", "d": "d"}
    normalized = _age_for_math(value).replace("and", " ")
    return " ".join(amount + units[unit[0].lower()]
                    for amount, unit in _AGE_COMPONENT.findall(normalized))


def _primary_diagnosis(sheet: dict) -> str:
    """Use an explicit designation or the first saved diagnosis, without inference."""
    if "a" in (sheet.get("import_warnings") or {}):
        return "Unknown"
    fields = sheet.get("fields") or {}
    value = fields.get("Diagnoses", "") if isinstance(fields, dict) else None
    if not isinstance(value, str):
        return "Unknown"
    lines = [line.strip() for line in value.splitlines()
             if line.strip() and not _DIAGNOSIS_HEADING.fullmatch(line.strip())]
    # Imported numbered diagnoses already have continuation lines combined.
    # Apply the same list convention to manually edited numbered/bulleted text.
    entries = []
    numbered = any(_DIAGNOSIS_ITEM.match(line) for line in lines)
    for line in lines:
        if _DIAGNOSIS_ITEM.match(line):
            text = _DIAGNOSIS_ITEM.sub("", line, count=1).strip()
            if text:
                entries.append(text)
        elif numbered and entries and not _PRIMARY_PREFIX.fullmatch(line):
            entries[-1] += " " + line
        else:
            entries.append(line)
    for index, entry in enumerate(entries):
        prefix = _PRIMARY_PREFIX.fullmatch(entry)
        if prefix:
            return prefix[1].strip() or (entries[index + 1] if index + 1 < len(entries) else "Unknown")
        suffix = _PRIMARY_SUFFIX.search(entry)
        if suffix:
            return entry[:suffix.start()].strip() or "Unknown"
    return entries[0] if entries else "-"


def _is_chest_xray(name: str) -> bool:
    # The recurring classifier also accepts other XR orders mentioning chest.
    # Require the title to identify a chest radiograph as its ordered study.
    if not _CHEST_XRAY_PREFIX.match(normalized(name)):
        return False
    kind = classify_order(name)
    return kind is not None and kind.category == "Chest X-ray"


def _daily_cadence(value: str) -> bool | None:
    """Distinguish explicit daily, known non-daily, and unreadable schedules."""
    value = normalized(value)
    if value in {"qd", "q.d.", "q.d", "q day", "qday", "every day", "daily am", "daily pm",
                 "qam", "q am", "q.a.m.", "q.a.m", "once daily", "once a day", "once per day"}:
        return True
    if (value in {"once", "one time", "one-time", "stat", "now", "qod", "q.o.d.", "q.o.d",
                  "every other day", "every other morning", "twice a day", "twice per day"}
            or re.search(r"\b(?:prn|as needed|on call)\b", value)):
        return False
    frequency = recurring_frequency("Recurring (" + value + ")")
    if frequency is None or frequency == "Morning draw":
        return None
    return frequency in {"Daily", "Daily imaging", "Every morning", "Every evening", "Nightly",
                         "Q24H", "Q1440MIN", "Q1D"}


def _daily_cxr_status(sheet: dict) -> bool | None:
    """Prefer the active snapshot and never revive old R after an AH failure."""
    warnings = sheet.get("import_warnings") or {}
    if "ah" in warnings:
        return None
    if "active_orders" in sheet:
        data = sheet["active_orders"]
        # Failed AH imports retain this explicit None after their warning is
        # acknowledged. Only a sheet with no AH key may use legacy R evidence.
        if data is None:
            return None
        try:
            validate_active_orders(data)
        except (ValueError, TypeError, KeyError, AttributeError):
            return None
        unclear = False
        for row in data["rows"]:
            if row["category"] != "imaging":
                continue
            if (_CHEST_XRAY_PREFIX.match(normalized(row["name"]))
                    and INACTIVE_TITLE.search(row["name"])):
                unclear = True
                continue
            if not _is_chest_xray(row["name"]):
                continue
            daily = _daily_cadence(row["frequency"])
            if daily is True:
                return True
            unclear = unclear or daily is None
        return None if unclear else False
    if "r" in warnings:
        return None
    try:
        orders = selected_orders(sheet.get("recurring_orders"))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    # R keeps a filtered set of recurring orders, with no active reconciliation.
    # A selected daily chest order supports Yes, but absence cannot establish No.
    for row in orders:
        if (_is_chest_xray(row["name"]) and not INACTIVE_TITLE.search(row["name"])
                and _daily_cadence(recurring_frequency(row["timing"])) is True):
            return True
    return None


def _respiratory_support(sheet: dict) -> str:
    """Use the primary saved support snapshot, never a historical mode or airway."""
    warnings = sheet.get("import_warnings") or {}
    if any(key in warnings for key in ("cd", "c", "d")):
        return "Unknown"
    snapshot = sheet.get("ventilation")
    support = sheet.get("noninvasive", [])
    try:
        validate_ventilation(snapshot)
        validate_noninvasive(support)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "Unknown"
    if snapshot:
        # A manual current-mode edit also marks history order unconfirmed.
        # The primary supported mode still establishes the broad Vent category.
        if mode_rule(snapshot["mode"]) != "included":
            return "Unknown"
        # A blank explicit source mode can represent Ventilator On: No. Do not
        # restore that retained ventilator snapshot or combine it with NIV.
        if "sbs_vent_mode" in sheet and not sheet["sbs_vent_mode"].strip():
            return "Unknown"
        return "Unknown" if support else "Vent"
    names = {entry["device"] for entry in support}
    if names:
        # These include the parser's accepted flow/pressure-based entries.
        # Keep its existing choices instead of reclassifying their settings.
        return "/".join(label for name, label in _SUPPORT_LABELS.items() if name in names)
    return "Unknown" if sheet.get("sbs_vent_mode", "").strip() else "Not recorded"


def _size_text(match: re.Match | None) -> str | None:
    if match is None or Decimal(match["size"]) <= 0:
        return None
    return match["size"] + (" mm" if match["unit"] else "")


def _one_reported_size(values: list[str | None]) -> str | None:
    unique = {}
    for value in values:
        match = _EXACT_AIRWAY_SIZE.fullmatch(value) if value is not None else None
        key = (Decimal(match["size"]), (match["unit"] or "").casefold()) if match else None
        unique.setdefault(key, value)
    return next(iter(unique.values())) if len(unique) == 1 else None


def _reported_airway_size(row: dict) -> str | None:
    value = row.get("size", "").strip()
    if value or row["kind"] == "ETT":
        # ETT size is a dedicated editable field. A blank or conflicting field
        # must not be filled from an older label or the secured depth.
        return _size_text(_EXACT_AIRWAY_SIZE.fullmatch(value))
    label = row.get("label", "").strip()
    matches = list(_NAMED_TRACH_SIZE.finditer(label))
    if matches:
        if any(re.match(r"\s*(?:[-/,(]|\b(?:to|or|and)\b)\s*\d", label[match.end():], re.I)
               or re.match(r"\s*(?:cm|centimeters?|centimetres?|fr|french|inches?|inch|m|meters?|metres?)\b",
                           label[match.end():], re.I)
               for match in matches):
            return None
        return _one_reported_size([_size_text(match) for match in matches])
    # Existing Epic trach labels explicitly end in the nominal product size,
    # e.g. Trach Bivona Cuffed 4.0. Do not add mm to a nominal size, or borrow
    # an arbitrary number from tube length, secured depth, or a French gauge.
    short = _TRACH_PREFIX.sub("", label, count=1)
    return _size_text(_TRACH_NOMINAL_SIZE.fullmatch(short))


def _airway_size(sheet: dict) -> tuple[str, bool]:
    current = []
    history = []
    unavailable = False
    for section in ("u", "v"):
        warnings = sheet.get("import_warnings", {}).get(section, [])
        failed = any(item.get("action") in {"devices_hidden", "neuro_devices_hidden", "not_imported", "not_updated"}
                     or item.get("code") == "section_boundary" for item in warnings)
        if failed:
            unavailable = True
            continue
        data = devices_for_output(sheet, section)
        for row in (data or {}).get("rows", []):
            if row.get("kind") not in {"ETT", "Trach"} or not row.get("include", False):
                continue
            # Match the handoff inventory's explicit removal flag. Assessment
            # prose cannot establish chronology or remove an active airway.
            if row.get("removed", False):
                if row["kind"] == "ETT":
                    history.append(row)
            else:
                current.append(row)
    selected = current or ([] if unavailable else history)
    if not selected:
        return ("Unknown" if unavailable else "Not recorded", False)
    parts = []
    for kind in ("ETT", "Trach"):
        candidates = [row for row in selected if row["kind"] == kind]
        if not candidates:
            continue
        # Insertion dates and source row order are not assessment chronology.
        value = _one_reported_size([_reported_airway_size(row) for row in candidates])
        parts.append(kind + " " + (value or "Unknown"))
    return " / ".join(parts), not bool(current)


def _access_type(row: dict, kind: str) -> str:
    if kind == "PICC":
        return "PICC"
    label = row.get("label", "")
    if re.search(r"\bBroviac\b", label, re.I):
        return "Broviac"
    if re.search(r"\bHickman\b", label, re.I):
        return "Hickman"
    if re.search(r"\b(?:Port[- ]?a[- ]?cath|Implanted\s+Port)\b", label, re.I):
        return "Port"
    if re.search(r"\b(?:Hemodialysis|Dialysis)\s+Catheter\b", label, re.I):
        return "HD catheter"
    return "CVL"


def _central_identity(row: dict, kind: str, access_type: str) -> tuple:
    if access_type in {"Broviac", "Hickman"}:
        # The same named catheter can be repeated with or without a CVC prefix.
        copy = dict(row, label=_CENTRAL_PREFIX.sub("", row["label"], count=1))
        return _line_identity(copy, kind)
    return _line_identity(row, kind)


def _foley_identity(row: dict) -> tuple:
    label = _FOLEY_PREFIX.sub("Foley", " ".join(row["label"].split()), count=1)
    inserted = insertion_date(row.get("date", ""))
    date = inserted.isoformat() if inserted is not None else row.get("date", "")
    return tuple(" ".join(value.split()).casefold() for value in (
        label, date, row.get("size", ""), row.get("secured", ""),
    ))


def _device_entries(sheet: dict, instant: datetime) -> tuple[list, list, bool, bool]:
    central = []
    foleys = []
    seen_central = set()
    seen_foley = set()
    unavailable = False
    observed_snapshot = False
    for section in ("u", "v"):
        warnings = sheet.get("import_warnings", {}).get(section, [])
        if any(item.get("action") in {"devices_hidden", "neuro_devices_hidden", "row_omitted", "not_imported"}
               for item in warnings):
            unavailable = True
        data = devices_for_output(sheet, section)
        if data is None:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
            unavailable = True
            continue
        observed_snapshot = True
        for row in data["rows"]:
            if not isinstance(row, dict) or not isinstance(row.get("label"), str) or "kind" not in row:
                unavailable = True
                continue
            if not row.get("include", False) or row.get("removed", False):
                continue
            kind = _output_kind(row)
            inserted = insertion_date(row.get("date", ""))
            days = line_day_number(row.get("date", ""), instant)
            insertion_iso = inserted.isoformat() if inserted is not None else ""
            if kind in {"CVC", "PICC"}:
                access_type = _access_type(row, kind)
                identity = _central_identity(row, kind, access_type)
                if identity not in seen_central:
                    seen_central.add(identity)
                    central.append({"type": access_type, "days": days,
                                    "alert": days is not None and days >= CENTRAL_ALERT_DAY,
                                    "insertion_date": insertion_iso})
            if _foley(row, kind):
                identity = _foley_identity(row)
                if identity not in seen_foley:
                    seen_foley.add(identity)
                    foleys.append({"days": days, "insertion_date": insertion_iso})
    return central, foleys, unavailable, not observed_snapshot or unavailable


def _day_text(days: int | None, alert: bool = False) -> str:
    return "Unknown" if days is None else str(days) + (" !" if alert else "")


def _cell(lines: list[str], unavailable: bool) -> str:
    values = list(lines)
    if unavailable:
        values.append("Unknown")
    return "\n".join(values) if values else "-"


def safety_cover_rows(sheets: list[dict], printed_at: datetime | None = None) -> list[dict]:
    """Return one room row per selected handoff, in exactly the supplied order.

    Display cells use COVER_COLUMNS. Typed central_lines and foleys retain
    paired day counts and insertion dates for print styling or clock refresh.
    Explicitly failed device sources append Unknown after other known entries.
    No source record is modified and no patient identifier is inferred.
    """
    if not isinstance(sheets, list) or len(sheets) > 100:
        raise ValueError("The safety cover requires a list of at most 100 handoffs.")
    instant = clock(printed_at)
    result = []
    for sheet in sheets:
        if not isinstance(sheet, dict) or not isinstance(sheet.get("room"), str) or not sheet["room"].strip():
            raise ValueError("Each safety-cover handoff needs its saved room label.")
        central, foleys, unavailable, unknown = _device_entries(sheet, instant)
        respiratory = face_respiratory(sheet, include_peep=True)
        screening = face_screening(sheet, as_of=instant)
        airway_size, airway_history = _airway_size(sheet)
        order = capd_order_status(sheet)
        daily_cxr = _daily_cxr_status(sheet)
        capd_value = None
        if has_current_capd(sheet):
            capd_value = int(score_text(sheet["neuro_vitals"]["y"][0]["value"]))
        capd_alert = capd_value is not None and capd_value >= CAPD_ALERT_SCORE
        capd_order_text = "Unknown" if order is None else "Yes" if order else "No"
        capd_score_text = "Not recorded" if capd_value is None else str(capd_value) + (" !" if capd_alert else "")
        result.append({
            "room": sheet["room"],
            "age": _recorded_age(sheet),
            "dosing_weight": _med_dosing_weight(sheet),
            "primary_diagnosis": _primary_diagnosis(sheet),
            **respiratory,
            **screening,
            "airway_size": airway_size,
            "airway_history": airway_history,
            "central_access": _cell([line["type"] for line in central], unavailable),
            "central_days": _cell([_day_text(line["days"], line["alert"]) for line in central], unavailable),
            "central_line": _cell([line["type"] + " " + _day_text(line["days"], line["alert"]) for line in central], unavailable),
            "foley_days": _cell(["Day unk" if foley["days"] is None else _day_text(foley["days"])
                                 for foley in foleys], unavailable),
            "capd_order": capd_order_text,
            "capd_score": capd_score_text,
            "capd": capd_order_text + "/" + capd_score_text,
            "ppi": "Yes" if _has_ppi(sheet, instant) else "No",
            "labs": "Yes" if _has_lab_orders(sheet) else "No",
            "daily_cxr": "Unknown" if daily_cxr is None else "Yes" if daily_cxr else "No",
            "daily_cxr_value": daily_cxr,
            "central_lines": central,
            "foleys": foleys,
            "central_alert": any(line["alert"] for line in central),
            "capd_alert": capd_alert,
            "capd_value": capd_value,
            "capd_order_value": order,
            "device_source_unavailable": unavailable,
            "device_data_unknown": unknown,
        })
    return result
