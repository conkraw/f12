"""Compact schedules from an explicitly active inpatient order report.

Diagnostic schedules, selected nursing/therapy-order flags, an explicit EVD
drain setting, and PCA settings linked to a current medication title are retained.
Other medication details, free-text comments, and patient source text are not saved.
The CAPD order flag is independent of a documented CAPD score.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from pca import (bind_pca_settings, current_pca_title, parse_pca_tail, pca_drug,
                 pca_heading, validate_pca_settings)


ERROR = "The active orders report could not be read completely. Copy the complete Active Orders section."
STATUS_ERROR = "The supplied order report has an unclear active status. Copy the current Active Orders section."
HEADER = re.compile(r"^Active\s+(?:(?:IP|Inpatient)\s+)?Orders\s*:?$", re.I)
CAPD_TITLE = "cornell assessment of pediatric delirium"
MECHANICAL_ORDER = (
    ("SCD", re.compile(r"^(?:apply\s+)?(?:sequential\s+compression\s+devices?|scds?)(?=$|[\s(:,;/-])", re.I)),
    ("TEDS", re.compile(r"^(?:apply\s+)?(?:t\.?e\.?d\.?(?:s|\s*\(s\))?\s+(?:stockings?|hose))(?=$|[\s(:,;/-])", re.I)),
)
MECHANICAL_NON_ORDER = re.compile(
    r"\b(?:education|teaching|documentation|assessment|review|refusal|refused|contraindicated)\b"
    r"|\b(?:do\s+not|don't|not\s+(?:ordered|needed|indicated|applied))\b", re.I)
INACTIVE_TITLE = re.compile(r"\b(?:discontinued|cancelled|canceled|completed|held|on\s+hold)\b", re.I)
EVD_ORDER = re.compile(
    r"^drain\s*/\s*tube care\s*[-:\u2013\u2014]\s*neuro\s*;\s*"
    r"(?:external ventricular drain(?:age)?|evd)\s*(?=;|$)", re.I)
EVD_DRAIN_MODE = re.compile(
    r"(?:cont(?:\.|inuous)?|intermittent) drain(?:age)?"
    r"(?: with (?:cont(?:\.|inuous)?|intermittent) monitor(?:ing)?)?|open(?: to drain)?", re.I)
EVD_SETTING = re.compile(r"[+-]?[0-9]{1,3}(?:\.[0-9]{1,2})?(?: ?(?:cm ?H[2₂]O|mm ?Hg))?", re.I)
THERAPY_CATEGORIES = {"pt": "PT", "physical therapy": "PT", "ot": "OT", "occupational therapy": "OT"}
THERAPY_ORDER = {
    kind: re.compile(
        rf"^(?:{title}\s+(?:eval(?:uate|uation)?(?:\s+(?:and|&)\s+treat(?:ment)?)?|treat(?:ment)?|consult|referral)"
        rf"|(?:inpatient\s+)?(?:consult|referral)\s+(?:to|for)\s+{title})(?=$|[\s(:,;/-])", re.I)
    for kind, title in (("PT", r"(?:pt|physical\s+therapy)"),
                        ("OT", r"(?:ot|occupational\s+therapy)"))
}
THERAPY_NON_ORDER = re.compile(
    r"\b(?:education|teaching|documentation|screening|review|refusal|refused|contraindicated)\b"
    r"|\b(?:do\s+not|don't|not\s+(?:ordered|needed|indicated))\b", re.I)
FIELD = re.compile(r"^([^:]{1,100}):\s*(.*)$")
EMPTY = {"none", "no active orders", "no active orders to display", "no orders to display"}
RELEVANT_CATEGORIES = {
    "lab": "lab", "labs": "lab", "laboratory": "lab",
    "microbiology": "lab", "pathology": "lab",
    "point of care testing": "lab", "point of care testing - docked device": "lab",
    "imaging": "imaging", "radiology": "imaging",
    "echocardiography": "imaging", "ecg": "imaging", "ekg": "imaging",
}
OTHER_CATEGORIES = {
    "nursing", "diet", "code status", "medications", "respiratory care", "iv",
    "consult", "ot", "pt", "slp", "therapeutic recreation orderables",
    "restraints", "isolation", "cardiac cath", "transfusion administration",
    "precaution", "precautions", "nourishments", "procedures", "surgery",
    "admission", "transfer", "discharge", "nutrition", "therapy",
}
KNOWN_CATEGORIES = set(RELEVANT_CATEGORIES) | OTHER_CATEGORIES | set(THERAPY_CATEGORIES)
SCHEDULE_FIELDS = {"frequency", "number of occurrences"}
STATUS_FIELDS = {"status", "order status"}
ORDER_FIELDS = SCHEDULE_FIELDS | STATUS_FIELDS | {
    "order comments", "comments", "scheduling instructions", "dose", "route", "linked order", "start", "end",
    "start date", "end date", "start time", "end time", "priority", "collection",
}


@dataclass
class ActiveOrdersResult:
    data: dict | None = None
    issues: list[str] = field(default_factory=list)
    error: str = ""


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u00a0", " ")).strip()


def _key(value: str) -> str:
    return _clean(value).rstrip(":").casefold()


def _indent(raw: str) -> int:
    expanded = raw.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


def _text_value(value, limit: int) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= limit
            and not re.search(r"[\x00-\x1f\x7f]", value))


def _mechanical_order_kind(name: str) -> str:
    """Match a nursing order title, never a device mention in arbitrary prose."""
    if MECHANICAL_NON_ORDER.search(name):
        return ""
    for kind, pattern in MECHANICAL_ORDER:
        if pattern.match(_clean(name)):
            return kind
    return ""


def _therapy_order_kind(name: str, category: str) -> str:
    """Match an explicit therapy order within its corresponding PT/OT category."""
    kind = THERAPY_CATEGORIES.get(category)
    if not kind or THERAPY_NON_ORDER.search(name):
        return ""
    return kind if THERAPY_ORDER[kind].match(_clean(name)) else ""


def _evd_order_setting(name: str, values: dict) -> str | None:
    """Ignore unrelated or inactive orders. Return an empty value for an unclear EVD order."""
    if not EVD_ORDER.match(name) or INACTIVE_TITLE.search(name):
        return None
    if any(_key(values[key]) != "active" for key in STATUS_FIELDS if key in values):
        return None
    if any(_key(values[key]) != "until discontinued" and INACTIVE_TITLE.search(values[key])
           for key in SCHEDULE_FIELDS if key in values):
        return None
    # Only use the final structured field. Order comments can contain unrelated
    # ICP limits and volumes. Preserve a unit only if it was actually supplied.
    fields = [field.strip() for field in name.split(";")]
    if (all(values.get(key) for key in SCHEDULE_FIELDS)
            and len(fields) == 4 and EVD_DRAIN_MODE.fullmatch(fields[2])
            and EVD_SETTING.fullmatch(fields[3])):
        return fields[3]
    return ""


def validate_active_orders(data: dict | None) -> None:
    """Validate the small saved snapshot without accepting arbitrary source fields."""
    if data is None:
        return
    optional = {"mechanical_prophylaxis", "therapy_orders", "pca_settings", "evd_setting"}
    if not isinstance(data, dict) or set(data) - optional != {"schema", "rows", "capd_ordered"}:
        raise ValueError("The active orders record has an invalid structure.")
    if type(data["schema"]) is not int or data["schema"] != 1 or type(data["capd_ordered"]) is not bool:
        raise ValueError("The active orders record has an invalid version or CAPD order flag.")
    if not isinstance(data["rows"], list) or len(data["rows"]) > 500:
        raise ValueError("The active orders list is invalid or too large.")
    if "mechanical_prophylaxis" in data:
        mechanical = data["mechanical_prophylaxis"]
        if (not isinstance(mechanical, list)
                or mechanical not in ([], ["SCD"], ["TEDS"], ["SCD", "TEDS"])):
            raise ValueError("The mechanical prophylaxis order flags are invalid.")
    if "therapy_orders" in data:
        therapy = data["therapy_orders"]
        if not isinstance(therapy, list) or therapy not in ([], ["PT"], ["OT"], ["PT", "OT"]):
            raise ValueError("The therapy order flags are invalid.")
    if "pca_settings" in data:
        validate_pca_settings(data["pca_settings"])
    if "evd_setting" in data and not (isinstance(data["evd_setting"], str)
                                      and EVD_SETTING.fullmatch(data["evd_setting"])):
        raise ValueError("The ordered EVD setting is invalid.")
    for row in data["rows"]:
        if not isinstance(row, dict) or set(row) != {"category", "name", "frequency", "duration"}:
            raise ValueError("An active order row has an invalid structure.")
        if not isinstance(row["category"], str) or row["category"] not in {"lab", "imaging"}:
            raise ValueError("An active order category is invalid.")
        if not (_text_value(row["name"], 500) and _text_value(row["frequency"], 200)
                and _text_value(row["duration"], 200)):
            raise ValueError("An active order name or schedule is invalid.")


def parse_active_orders(block: str) -> ActiveOrdersResult:
    """Read one complete report, retaining diagnostics and selected order flags.

    The enclosing AH dividers are validated by the SmartPhrase parser. This
    reader also requires the report's own Active Orders heading and complete
    schedule fields for every relevant entry. A failed parse has no data.
    """
    out = ActiveOrdersResult()
    if not isinstance(block, str) or len(block) > 150_000:
        out.error = ERROR
        return out
    lines = block.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").splitlines()
    nonempty = [i for i, raw in enumerate(lines) if raw.strip()]
    if not nonempty or not HEADER.fullmatch(_clean(lines[nonempty[0]])):
        out.error = STATUS_ERROR
        return out
    data = {"schema": 1, "rows": [], "capd_ordered": False}
    category = ""
    pending = None
    in_comments = False
    seen_rows = set()
    saw_entry = False
    saw_empty = False
    pca_orders = {}
    pca_settings = {}
    evd_settings = set()

    def finish() -> None:
        nonlocal pending
        if pending is None:
            return
        is_capd = category == "nursing" and _key(pending["name"]) == CAPD_TITLE
        mechanical = _mechanical_order_kind(pending["name"]) if category == "nursing" else ""
        therapy = _therapy_order_kind(pending["name"], category)
        if category == "nursing":
            setting = _evd_order_setting(pending["name"], pending["fields"])
            if setting is not None:
                evd_settings.add(setting)
        pca = pca_drug(pending["name"]) if category == "medications" else ""
        if pca:
            values = pending["fields"]
            if (current_pca_title(pending["name"]) and values.get("frequency")
                    and all(_key(values[key]) == "active" for key in STATUS_FIELDS if key in values)):
                pca_orders.setdefault(pca, []).append(pending["name"])
        relevant = category in RELEVANT_CATEGORIES or is_capd or bool(mechanical) or bool(therapy)
        if (relevant or (category == "nursing" and _key(pending["name"]).startswith(CAPD_TITLE))) and re.search(
                r"\b(?:discontinued|cancelled|canceled|completed)\b", pending["name"], re.I):
            raise ValueError(STATUS_ERROR)
        if (mechanical or therapy) and INACTIVE_TITLE.search(pending["name"]):
            raise ValueError(STATUS_ERROR)
        if relevant:
            values = pending["fields"]
            if not all(values.get(key) for key in SCHEDULE_FIELDS):
                raise ValueError(ERROR)
            if any(_key(values[key]) != "active" for key in STATUS_FIELDS if key in values):
                raise ValueError(STATUS_ERROR)
            if is_capd:
                data["capd_ordered"] = True
            elif mechanical:
                devices = data.setdefault("mechanical_prophylaxis", [])
                if mechanical not in devices:
                    devices.append(mechanical)
                    devices.sort(key=("SCD", "TEDS").index)
            elif therapy:
                therapies = data.setdefault("therapy_orders", [])
                if therapy not in therapies:
                    therapies.append(therapy)
                    therapies.sort(key=("PT", "OT").index)
            else:
                row = {"category": RELEVANT_CATEGORIES[category], "name": pending["name"],
                       "frequency": values["frequency"], "duration": values["number of occurrences"]}
                signature = tuple(row[key] for key in ("category", "name", "frequency", "duration"))
                if signature not in seen_rows:
                    data["rows"].append(row)
                    seen_rows.add(signature)
        pending = None

    try:
        for index in range(nonempty[0] + 1, len(lines)):
            raw = lines[index]
            text = _clean(raw)
            if not text:
                continue
            indent = _indent(raw)
            key = _key(text)
            if HEADER.fullmatch(text):
                raise ValueError(STATUS_ERROR)
            if (indent == 0 and re.match(r"^(?:inactive|discontinued|completed|cancelled|canceled|all|historical)\s+orders\b", text, re.I)):
                raise ValueError(STATUS_ERROR)
            if indent == 0 and key in EMPTY:
                if saw_entry or category:
                    raise ValueError(ERROR)
                saw_empty = True
                continue
            if indent == 0 and key in KNOWN_CATEGORIES:
                if saw_empty:
                    raise ValueError(ERROR)
                finish()
                category = key
                in_comments = False
                continue
            field_match = FIELD.fullmatch(text)
            field_key = _key(field_match[1]) if field_match else ""
            if field_key in ORDER_FIELDS and pending is not None and indent > pending["indent"]:
                # Nothing from a free-text comment becomes an order or saved field.
                if field_key in {"order comments", "comments", "scheduling instructions"}:
                    in_comments = True
                    continue
                value = _clean(field_match[2])
                if field_key in SCHEDULE_FIELDS | STATUS_FIELDS:
                    old = pending["fields"].get(field_key)
                    if old is not None and old != value:
                        raise ValueError(ERROR)
                    pending["fields"][field_key] = value
                in_comments = False
                continue
            if in_comments and pending is not None and (indent == 0 or indent > pending["indent"]):
                continue
            if indent == 0 and pca_heading(text):
                tail = parse_pca_tail(lines[index:])
                if tail is not None:
                    finish()
                    pca_settings = tail
                    break
            if indent == 0:
                # Unknown report categories may be skipped, but an unindented
                # order followed by its fields is a damaged relevant record.
                following = next((line for line in lines[index + 1:] if line.strip()), "")
                next_field = FIELD.fullmatch(_clean(following))
                if (not category or category in RELEVANT_CATEGORIES or category in THERAPY_CATEGORIES or category == "nursing") and (
                        not following or (next_field and _key(next_field[1]) in ORDER_FIELDS)):
                    raise ValueError(ERROR)
                finish()
                category = key
                in_comments = False
                continue
            if not category or saw_empty:
                raise ValueError(ERROR)
            if field_key in ORDER_FIELDS:
                # A field with no order, or without deeper indentation, must
                # never become the name of a new test.
                raise ValueError(ERROR)
            if pending is not None and indent > pending["indent"]:
                if category in RELEVANT_CATEGORIES or _therapy_order_kind(pending["name"], category) or (
                        category == "nursing" and (
                            _key(pending["name"]) == CAPD_TITLE or _mechanical_order_kind(pending["name"]))):
                    raise ValueError(ERROR)
                continue
            finish()
            pending = {"name": text, "indent": indent, "fields": {}}
            saw_entry = True
            in_comments = False
        finish()
        if len(evd_settings) == 1 and "" not in evd_settings:
            data["evd_setting"] = evd_settings.pop()
        elif len(evd_settings) > 1:
            out.issues.append("EVD orders differ. Check the setting in Epic.")
        pca_records = bind_pca_settings(pca_settings, pca_orders)
        if pca_records:
            data["pca_settings"] = pca_records
        validate_active_orders(data)
    except (ValueError, TypeError, KeyError) as exc:
        out.error = STATUS_ERROR if str(exc) == STATUS_ERROR else ERROR
        return out
    out.data = data
    return out


_NAMES = {
    "basic metabolic panel": "BMP", "comprehensive metabolic panel": "CMP",
    "cbc and differential": "CBC", "cbc auto differential": "CBC",
    "complete blood count": "CBC", "cbc": "CBC", "magnesium": "Mg",
    "phosphorus": "Phos", "phosphate": "Phos", "potassium": "K",
    "sodium": "Na", "chloride": "Cl", "calcium": "Ca",
    "calcium, ionized": "iCa", "ionized calcium": "iCa",
    "aptt": "PTT", "protime-inr": "PT/INR", "triglycerides": "TG",
    "digoxin level": "Digoxin", "n-terminal probnp": "NT-proBNP",
    "c reactive protein, quantitation": "CRP", "c-reactive protein": "CRP",
    "procalcitonin test": "Procalcitonin", "vitamin d 25 hydroxy": "25-OH Vit D",
    "heparin low molecular weight": "Xa Level",
    "blood gas, venous": "VBG", "venous blood gas": "VBG",
    "blood gas, arterial": "ABG", "arterial blood gas": "ABG",
    "blood gas, capillary": "CBG", "capillary blood gas": "CBG",
    "blood culture": "Blood cx", "blood culture detection": "Blood cx detection",
    "mrsa surveillance (np), on admission": "MRSA screen",
    "ecg 12 lead": "ECG", "ekg 12 lead": "ECG",
    "pediatric transthoracic echo (tte)": "Echo",
}


def _short_name(value: str) -> str:
    # Facility-only suffixes do not change the ordered test.
    name = value.strip()
    suffix = re.search(r"\s*\(([^()]*)\)\s*$", name)
    if suffix:
        words = re.findall(r"[A-Za-z]+", suffix[1].upper())
        if "ONLY" in words and set(words) <= {"HMC", "SJR", "LMC", "HSM", "HPD", "ONLY", "AND"}:
            name = name[:suffix.start()].strip()
    key = _key(name)
    if key in _NAMES:
        return _NAMES[key]
    if re.fullmatch(r"xr chest (?:1 view|portable)", key):
        return "CXR"
    chest_views = re.fullmatch(r"xr chest (\d+) views?", key)
    if chest_views:
        return "CXR " + chest_views[1] + "V"
    gas = re.fullmatch(r"poc\s+(cg\d+)\s+(venous|arterial|capillary)\s+by\s+istat", key)
    if gas:
        return {"venous": "VBG", "arterial": "ABG", "capillary": "CBG"}[gas[2]] + "/" + gas[1].upper()
    return name


def _short_frequency(value: str) -> str:
    text = _clean(value)
    key = text.casefold()
    mapped = {
        "daily": "QD", "daily am": "QD AM", "every day": "QD", "q day": "QD",
        "every other day": "QOD", "q week": "Weekly", "weekly": "Weekly",
        "once": "x1", "stat": "STAT", "am draw": "AM draw",
        "prn": "PRN", "bid": "BID", "tid": "TID", "qid": "QID",
    }
    if key in mapped:
        return mapped[key]
    interval = re.fullmatch(r"(?:q\s*|every\s+)(\d+)\s*(?:h|hr|hrs|hour|hours)(\s+prn)?", key)
    if interval:
        return "Q" + interval[1] + (" PRN" if interval[2] else "")
    if re.fullmatch(r"q\s+(?:(?:mon|tues?|wed|thurs?|fri|sat|sun)(?:\s*[/,]\s*)?)+", key):
        days = re.findall(r"mon|tues?|wed|thurs?|fri|sat|sun", key)
        return "/".join(day[:3].title() for day in days)
    if key == "daily prn":
        return "QD PRN"
    return text


def _duration_suffix(value: str, frequency: str, category: str) -> str:
    text = _clean(value)
    if text.casefold() in {"until specified", "until discontinued"}:
        return ""
    duration = re.fullmatch(r"(\d+)\s*(days?|weeks?|hours?|occurrences?)", text, re.I)
    if not duration:
        return " x " + text
    count = int(duration[1])
    unit = duration[2].casefold()
    if unit.startswith("occurrence"):
        if count == 1:
            return "" if frequency in {"x1", "STAT"} else " x1"
        return " x " + str(count) + (" draws" if category == "lab" else " studies")
    singular = {"d": "day", "w": "week", "h": "hour"}[unit[0]]
    return " x " + str(count) + " " + singular + ("s" if count != 1 else "")


def active_orders_text(data: dict | None) -> str:
    """Render chest X-rays, labs, PT/OT, then CAPD in one compact schedule."""
    validate_active_orders(data)
    if data is None:
        return ""
    groups = {"lab": [], "imaging": []}
    seen = set()
    for row in data["rows"]:
        signature = tuple(row[key] for key in ("category", "name", "frequency", "duration"))
        if signature in seen:
            continue
        seen.add(signature)
        name = _short_name(row["name"])
        if row["category"] == "imaging" and not re.fullmatch(r"CXR(?: \d+V)?", name):
            continue
        frequency = _short_frequency(row["frequency"])
        label = (name + " " + frequency
                 + _duration_suffix(row["duration"], frequency, row["category"]))
        groups[row["category"]].append(label)
    items = groups["imaging"] + groups["lab"]
    if data.get("therapy_orders"):
        items.append("/".join(data["therapy_orders"]))
    if data["capd_ordered"]:
        items.append("CAPD screening")
    return ", ".join(items)


_LAB_DISPLAY_GROUPS = (
    ("cbc", "cbc with differential", "cbc with auto differential", "complete blood count with differential"),
    ("bmp", "basic metabolic panel"),
    ("cmp", "comprehensive metabolic panel"),
    ("mg", "magnesium"),
    ("phos", "phosphorus", "phosphate"),
    ("lft", "lfts", "hepatic function panel", "hepatic panel", "liver function panel", "liver panel", "liver function tests"),
    ("na", "sodium", "k", "potassium", "cl", "chloride", "co2", "carbon dioxide", "ca", "calcium", "ica", "ionized calcium", "glucose", "bun", "urea nitrogen", "creatinine", "albumin", "bilirubin", "tg", "triglycerides", "renal function panel"),
    ("pt/inr", "pt", "inr", "prothrombin time", "protime", "ptt", "aptt", "fibrinogen", "xa level", "anti-xa", "anti xa", "d-dimer"),
    ("abg", "vbg", "cbg", "blood gas", "lactate", "lactic acid"),
    ("digoxin", "vancomycin", "gentamicin", "tobramycin", "amikacin", "phenobarbital", "phenytoin", "valproic acid", "levetiracetam", "tacrolimus", "cyclosporine", "sirolimus", "theophylline", "caffeine"),
    ("crp", "c-reactive protein", "procalcitonin", "esr", "sedimentation rate", "blood cx", "blood cx detection", "blood culture", "urine culture", "respiratory culture", "mrsa screen"),
)
_LAB_DISPLAY_RANK = {
    name: group for group, names in enumerate(_LAB_DISPLAY_GROUPS) for name in names
}


def _lab_sort_key(row: dict) -> tuple:
    """Group common tests without changing or omitting unfamiliar order names."""
    name = _key(_short_name(row["name"]))
    rank = _LAB_DISPLAY_RANK.get(name)
    if rank is None:
        # Qualifiers such as a gas cartridge, drug trough, or culture specimen
        # stay in the label while the test keeps its familiar display group.
        for candidate, group in _LAB_DISPLAY_RANK.items():
            if name.startswith(candidate) and re.match(r"[\s,(/-]", name[len(candidate):]):
                rank = group
                break
    if rank is None:
        rank = len(_LAB_DISPLAY_GROUPS)
    return (rank, name, _key(_short_frequency(row["frequency"])),
            _key(row["duration"]), _key(row["name"]), row["frequency"], row["duration"])


def _unique_order_rows(data: dict, category: str) -> list[dict]:
    rows = []
    seen = set()
    for row in data["rows"]:
        if row["category"] != category:
            continue
        signature = tuple(row[key] for key in ("category", "name", "frequency", "duration"))
        if signature not in seen:
            rows.append(row)
            seen.add(signature)
    return rows


def _order_row_text(row: dict) -> str:
    frequency = _short_frequency(row["frequency"])
    return (_short_name(row["name"]) + " " + frequency
            + _duration_suffix(row["duration"], frequency, row["category"]))


SCHEDULE_REVIEW_KEY = "  (* Review for de-escalation)"


def lab_schedule_text(data: dict | None, *, sheet: dict | None = None) -> str:
    """Render only lab orders in a consistent clinical sequence."""
    validate_active_orders(data)
    if data is None:
        return ""
    rows = sorted(_unique_order_rows(data, "lab"), key=_lab_sort_key)
    if not rows or sheet is None:
        return ", ".join(_order_row_text(row) for row in rows)
    from lab_review import ScheduleReview
    review = ScheduleReview(sheet)
    marks = [review.marked(_short_name(row["name"]), _short_frequency(row["frequency"]),
                           row["duration"]) for row in rows]
    text = ", ".join(("*" if mark else "") + _order_row_text(row)
                     for mark, row in zip(marks, rows))
    return text + (SCHEDULE_REVIEW_KEY if any(marks) else "")


def _visible_active_orders(sheet: dict | None) -> dict | None:
    if not isinstance(sheet, dict):
        return None
    warnings = sheet.get("import_warnings", {})
    if warnings is None:
        warnings = {}
    if not isinstance(warnings, dict) or "ah" in warnings:
        return None
    data = sheet.get("active_orders")
    if data is None:
        return None
    try:
        validate_active_orders(data)
    except (ValueError, TypeError, KeyError):
        return None
    return data


def neuro_care_text(sheet: dict | None) -> str:
    """Return explicitly ordered therapy and CAPD screening for Neuro Care."""
    data = _visible_active_orders(sheet)
    if data is None:
        return ""
    items = []
    if data.get("therapy_orders"):
        items.append("/".join(data["therapy_orders"]))
    if data["capd_ordered"]:
        items.append("CAPD screening")
    return ", ".join(items)


def ordered_evd_setting(sheet: dict) -> str:
    """Use only a validated, visible active-order snapshot."""
    data = sheet.get("active_orders")
    if not isinstance(data, dict) or "evd_setting" not in data:
        return ""
    return (_visible_active_orders(sheet) or {}).get("evd_setting", "")


def respiratory_imaging_text(sheet: dict | None) -> str:
    """Return chest X-ray schedules for Respiratory, with other imaging omitted."""
    data = _visible_active_orders(sheet)
    if data is None:
        return ""
    rows = _unique_order_rows(data, "imaging")
    return ", ".join(_order_row_text(row) for row in rows
                     if re.fullmatch(r"CXR(?: \d+V)?", _short_name(row["name"])))


def capd_order_status(sheet: dict) -> bool | None:
    """Return unknown for absent, rejected, or invalid active-order snapshots."""
    if not isinstance(sheet, dict) or "ah" in (sheet.get("import_warnings") or {}):
        return None
    data = sheet.get("active_orders")
    if data is None:
        return None
    try:
        validate_active_orders(data)
    except (ValueError, TypeError, KeyError):
        return None
    return data["capd_ordered"]


def mechanical_prophylaxis_text(sheet: dict | None) -> str:
    """Return the ordered mechanical devices for the Heme prophylaxis group."""
    if not isinstance(sheet, dict):
        return ""
    warnings = sheet.get("import_warnings") or {}
    if not isinstance(warnings, dict) or "ah" in warnings:
        return ""
    data = sheet.get("active_orders")
    if data is None:
        return ""
    try:
        validate_active_orders(data)
    except (ValueError, TypeError, KeyError):
        return ""
    return "/".join(data.get("mechanical_prophylaxis", []))
