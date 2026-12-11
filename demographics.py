"""Parse explicitly recorded demographic values without inference.

The I block owns measured/dosing weights. The N block owns admission date.
The A block owns hospital service and level of care.
Dosing-weight values are never substituted for measured weight or calculated
from doses, pump rates, relative ages, or any prior handoff.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
import re

WEIGHT = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>kg|g|lbs?|oz)\b(?!/)", re.I)
DOSE_HEADING = re.compile(r"^\s*(?:dosing\s+weight|dose\s+calculation\s+weight|dcw)\b\s*:?[ \t]*(.*)$", re.I)
DOSE_DOCUMENTATION = re.compile(
    r"(?:per\s+)?verbal\s+orders?\s+from\s+\S(?:.*?\S)?\s+"
    r"to\s+(?:input|enter|record)\s+(?:(?:med|medication)\s+)?"
    r"(?:dose|dosing)\s+weight\.?",
    re.I,
)
DOSE_DOCUMENTATION_INVALID = re.compile(
    r"\b(?:no|not|never|cannot|incorrect|invalid|unconfirmed|unknown|disregard|"
    r"ignore|cancel(?:led|ed)?|discontinu(?:e|ed)|hold|pending|error|\w+n['’]t)\b",
    re.I,
)
DATE_PREFIX = re.compile(r"^(\d{1,2}/\d{1,2}/(?:\d{4}|\d{2}))(?=\s|$)")
MISSING = {"", "-", "--", "---", "n/a", "na", "none", "not documented", "not recorded", "no data", "no results found"}
SERVICE_HEADING = re.compile(r"^\s*(?:hospital[ \t]+)?service\s*[:\uff1a][ \t]*(.*)$", re.I)
LEVEL_OF_CARE_HEADING = re.compile(r"^\s*level[ \t]+of[ \t]+care\s*[:\uff1a][ \t]*(.*)$", re.I)
LEVEL_OF_CARE_CODE = re.compile(r"\s*\[\s*\d+\s*\]\s*$")
LEVEL_OF_CARE_LABELS = {
    "intensive care": "ICU",
    "intermediate care": "PIMCU",
    "med surg": "Med Surg",
}
SERVICE_MISSING = MISSING | {"unknown", "no data recorded", "***"}
MAX_HOSPITAL_SERVICE = 200
MAX_LEVEL_OF_CARE = 200


def validate_hospital_service(value: str) -> None:
    if (not isinstance(value, str) or len(value) > MAX_HOSPITAL_SERVICE
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("The hospital service must be single-line text of at most 200 characters.")


def validate_level_of_care(value: str) -> None:
    if (not isinstance(value, str) or len(value) > MAX_LEVEL_OF_CARE
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("The level of care must be single-line text of at most 200 characters.")


@dataclass
class HospitalServiceResult:
    service: str = ""
    remainder: str = ""
    present: bool = False
    error: str = ""
    level_of_care: str = ""
    level_of_care_present: bool = False


def extract_a_demographics(block: str) -> HospitalServiceResult:
    """Remove labelled service and care values before parsing age/sex/diagnoses.

    Accept explicit Service or Hospital Service labels, with a same-line value
    or the next nonempty line. A blank field must never consume another
    heading, a numbered diagnosis, or a divider.
    Read both fields together so a blank field cannot consume text across
    a neighboring field that has already been removed.
    """
    out = HospitalServiceResult()
    remaining = []
    pending = ""
    for raw in block.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        text = raw.replace("\u00a0", " ").strip()
        service_heading = SERVICE_HEADING.fullmatch(text)
        care_heading = LEVEL_OF_CARE_HEADING.fullmatch(text)
        heading = service_heading or care_heading
        if heading:
            name = "service" if service_heading else "level_of_care"
            setattr(out, "present" if service_heading else "level_of_care_present", True)
            value = heading.group(1).strip()
            pending = name if not value else ""
            if pending:
                continue
        elif pending and text:
            name, pending = pending, ""
            boundary = (re.match(r"^[^:\uff1a]{1,100}[:\uff1a]", text)
                        or re.match(r"^(?:\d+[.)]\s+|[\u2022-]\s+)", text)
                        or re.fullmatch(r"([a-z])\1{7,}|(?:a[b-g]){4,}a?", text, re.I))
            if boundary:
                remaining.append(raw)
                continue
            value = text
        else:
            remaining.append(raw)
            continue
        value = " ".join(value.split())
        if name == "level_of_care":
            value = LEVEL_OF_CARE_CODE.sub("", value).strip()
        if (value.casefold().rstrip(".") in SERVICE_MISSING
                or re.fullmatch(r"@[^@]+@", value)):
            continue
        try:
            (validate_hospital_service if name == "service" else validate_level_of_care)(value)
        except ValueError as exc:
            out.error = str(exc)
            return out
        previous = getattr(out, name)
        if previous and previous.casefold() != value.casefold():
            label = "hospital services" if name == "service" else "levels of care"
            out.error = "Conflicting " + label + " were supplied in section A. Review the source."
            return out
        if not previous:
            setattr(out, name, value)
    out.remainder = "\n".join(remaining)
    return out


def extract_hospital_service(block: str) -> HospitalServiceResult:
    """Retain the existing section-A extraction API."""
    return extract_a_demographics(block)


def hospital_service_text(sheet: dict) -> str:
    """Display only the explicitly imported service from a valid A section."""
    if "a" in sheet.get("import_warnings", {}):
        return ""
    value = sheet.get("hospital_service", "").strip()
    return "Hospital Service: " + value if value else ""


def level_of_care_text(sheet: dict) -> str:
    """Abbreviate known descriptions for display without changing stored text."""
    if "a" in sheet.get("import_warnings", {}):
        return ""
    value = LEVEL_OF_CARE_CODE.sub("", sheet.get("level_of_care") or "").strip()
    value = LEVEL_OF_CARE_LABELS.get(" ".join(value.split()).casefold(), value)
    return "Level of Care: " + value if value else ""


def validate_dosing_weight(value: str) -> None:
    if not isinstance(value, str) or len(value)>80 or "\n" in value or "\r" in value:
        raise ValueError("The dosing weight is invalid.")
    if not value:
        return
    match=WEIGHT.fullmatch(value.strip())
    if not match or Decimal(match.group("value"))<=0:
        raise ValueError("Enter a recorded dosing weight with its unit, or leave it blank.")


def admission_date_value(value: str) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(r"(?:\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2})", value.strip()):
        raise ValueError("Enter a complete admission date, such as 10/11/2026, or leave it blank.")
    for form in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(),form)
        except ValueError:
            pass
    raise ValueError("The admission date is not a valid calendar date. Nothing was imported.")


def validate_admission_date(value: str) -> None:
    if not isinstance(value,str) or len(value)>32:
        raise ValueError("The saved admission date is invalid.")
    if value:
        admission_date_value(value)


@dataclass
class AdmissionResult:
    date: str = ""
    error: str = ""


def parse_admission(block: str) -> AdmissionResult:
    out=AdmissionResult()
    for raw in block.replace("\r\n","\n").replace("\r","\n").splitlines():
        text=raw.replace("\u00a0"," ").strip()
        if re.fullmatch(r"date of admission\s*:?",text,re.I):
            continue
        match=re.match(r"^date of admission\s*:\s*(.*)$",text,re.I)
        value=(match.group(1) if match else text).strip()
        if value.casefold().rstrip(".") in MISSING:
            continue
        try:
            date=admission_date_value(value)
            if out.date and admission_date_value(out.date)!=date:
                raise ValueError("Conflicting admission dates were supplied. Nothing was imported.")
        except ValueError as exc:
            out.error=str(exc)
            return out
        if not out.date:
            out.date=value
    return out


@dataclass
class DosingResult:
    measured_block: str = ""
    dosing_weight: str = ""
    issues: list[str] = field(default_factory=list)
    error: str = ""


def separate_dosing_weight(block: str) -> DosingResult:
    """Keep the labelled dose-weight area away from measured-weight parsing.

    Epic may repeat Dosing Weight / Dosing on separate lines and add a relative
    timestamp. It may append a verbal-order documentation comment to the
    value. Only an explicit weight within that area is accepted. Verbal-order
    comments must not supply a second weight or become part of the stored value.
    """
    out=DosingResult()
    measured=[]
    candidates=[]
    in_dosing=False
    for raw in block.replace("\r\n","\n").replace("\r","\n").splitlines():
        text=raw.replace("\u00a0"," ").strip()
        heading=DOSE_HEADING.match(text)
        if heading:
            in_dosing=True
            text=heading.group(1).strip()
        elif in_dosing and re.match(r"^(?:wt readings|(?:weight|wt)\s*:)",text,re.I):
            in_dosing=False
        if not in_dosing:
            measured.append(raw)
            continue
        low=re.sub(r"\s+"," ",text.casefold()).rstrip(".")
        if low in MISSING or low.rstrip(":")=="dosing" or text.startswith("*"):
            continue
        if re.fullmatch(r"(?:\d+\s+(?:minutes?|hours?|days?|weeks?|months?)\s+ago|today|yesterday)",low):
            continue  # Age of chart entry is not an admission or collection date.
        date_match=DATE_PREFIX.match(text)
        candidate=text[date_match.end():].strip() if date_match else text
        match=WEIGHT.match(candidate)
        if not match:
            out.error="A labelled dosing-weight value could not be read. Nothing was imported."
            return out
        tail=candidate[match.end():].strip()
        documentation = (
            DOSE_DOCUMENTATION.fullmatch(tail)
            and not WEIGHT.search(tail)
            and not DOSE_DOCUMENTATION_INVALID.search(tail)
        )
        if tail and not (tail.startswith(("(","*")) or re.fullmatch(r"\d+\s+(?:minutes?|hours?|days?|weeks?|months?)\s+ago",tail,re.I) or documentation):
            out.error="A labelled dosing-weight row contains unrecognized text. Nothing was imported."
            return out
        value=match.group("value")+" "+match.group("unit")
        try:
            validate_dosing_weight(value)
            date=admission_date_value(date_match.group(1)) if date_match else None
        except ValueError as exc:
            out.error=str(exc)
            return out
        candidates.append((date,value))
    out.measured_block="\n".join(measured)
    if candidates:
        if len({value for _,value in candidates})>1:
            if not all(date is not None for date,_ in candidates):
                out.error="Different dosing weights were supplied without complete dates. Nothing was imported."
                return out
            candidates.sort(key=lambda item:item[0],reverse=True)
            if len({value for date,value in candidates if date==candidates[0][0]})>1:
                out.error="Conflicting dosing weights share the same date. Nothing was imported."
                return out
            out.issues.append("Multiple dated dosing weights were supplied. The newest dated value is shown.")
        out.dosing_weight=candidates[0][1]
    return out


def demographic_weight_text(nutrition: dict | None, dosing_weight: str) -> str:
    """Show measured weight and dosing weight or the display-only 'none'.

    Missing dosing weights stay empty in storage. This label must never be used
    to infer a dose or make an otherwise blank room eligible for Print all.
    The untyped imported weight-chart z score remains editable and stored but
    is not printed. The patient column uses named WFL/BMI-for-age calculations.
    """
    from observations import validate_nutrition
    validate_nutrition(nutrition)
    validate_dosing_weight(dosing_weight)
    rows = []
    if nutrition and nutrition["include"]:
        rows.append("Weight: " + nutrition["weight"])
    rows.append("Dosing weight: " + (dosing_weight or "none"))
    return "\n".join(rows)
