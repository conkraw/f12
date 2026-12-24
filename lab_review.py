"""Display-only de-escalation review marks. No saved flags or changes to orders."""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from functools import cached_property

from lab_windows import clock, eligible_time
from labs import canonical, date_parts, HEPATIC
from recurring_orders import normalized as order_key, recurring_frequency

_HEPARIN = re.compile(r"^(?:unfractionated\s+)?(?:heparin|UFH)\b", re.I)
_NON_SYSTEMIC = re.compile(
    r"\b(?:flush(?:es|ing)?|locks?|hep[- ]?lock|taurolidine|intracatheter|"
    r"catheter|line[- ]?care|patency|keep (?:line |vein )?open|KVO|TKO|carrier|"
    r"irrigation|art(?:erial)?[- ]line|a[- ]line|line fluid|dialysis|CRRT)\b", re.I)
_UNIT_RATE = re.compile(r"\d\s*(?:units?|U)(?:\s*/\s*kg)?\s*/\s*(?:h|hrs?|hours?)\b", re.I)
_ZERO_RATE = re.compile(r"^\s*(?:0+(?:\.0+)?|\.0+)\s*(?:$|(?:units?|U|mL)\s*/)", re.I)
_DRIP = re.compile(r"\b(?:infusion|drip|gtt)\b", re.I)
# Match the specific line-fluid formulation in the local Epic report. Do not
# infer a dose from a concentration or a volume rate.
_LINE_FLUID = re.compile(
    r"^heparin(?: pf)? 1(?:\.0+)?\s*(?:units?|U)\s*/\s*mL in "
    r"(?:NaCl|sodium chloride) 0?\.45\s*%\s*(?:infusion)?$", re.I)


def heparin_infusion_status(sheet: dict, as_of: datetime | None = None) -> bool | None:
    """True for a visible active IV heparin order, False for none, None if uncertain."""
    from infusion_rates import continuous_order
    from medication_groups import is_prn
    from medications import normalized, visible
    from note_medications import _contexts, _status

    rows = sheet.get("medications")
    if not isinstance(rows, list) or "b" in sheet.get("import_warnings", {}):
        return None
    now = clock(as_of)
    unknown = False
    for row in rows:
        name, qualifiers = _contexts(row.get("name", ""))
        if not _HEPARIN.match(name) or not visible(row) or is_prn(row):
            continue
        details = " ".join([name, row.get("frequency", ""), row.get("custom_text", ""),
                            (row.get("category_path") or {}).get("name", "")])
        if _NON_SYSTEMIC.search(details) or (
                re.search(r"\bbolus\b", name, re.I) and not _DRIP.search(name)
                and not re.search(r"\bno bolus\b", name, re.I)):
            continue
        status, _ = _status(row, qualifiers, now)
        if status not in {"active", "sequence", "start_unverified"}:
            continue
        route = normalized(row.get("route", ""))
        if not route:
            unknown = True
            continue
        if route not in {"intravenous", "iv"}:
            continue
        dose = row.get("dose", "")
        rate = row.get("last_admin_rate") or row.get("last_rate") or dose
        if _ZERO_RATE.match(rate):
            continue
        units = _UNIT_RATE.search(rate) or _UNIT_RATE.search(dose)
        if (not units and _LINE_FLUID.fullmatch(name)
                and re.match(r"^\d+(?:\.\d+)?\s*mL\s*/\s*(?:h|hrs?|hours?)\b", dose, re.I)):
            continue
        continuous = continuous_order(row)
        if not continuous and row.get("frequency"):
            continue
        if not (units or _DRIP.search(name)):
            unknown |= continuous
            continue
        if (status != "active" or row.get("last_admin_status") == "unreadable"
                or (not units and not continuous)):
            unknown = True
            continue
        return True
    return None if unknown else False


_CBC = re.compile(r"(?:cbc|complete blood count)(?: cbc)?"
                  r"(?: (?:and |with |w |w o |without |no )?"
                  r"(?:(?:auto|automated|manual) )?diff(?:erential)?)?")
_COAG = re.compile(r"(?:coags?|coagulation)(?: panel| profile| studies| screen| tests)?"
                   r"|(?=.*\b(?:pt|protime|prothrombin time|inr)\b)"
                   r"(?:pt|protime|prothrombin time|inr|a?ptt|fib(?:rinogen)?)"
                   r"(?: (?:and )?(?:pt|protime|prothrombin time|inr|a?ptt|fib(?:rinogen)?)){0,3}")
_LIVER = re.compile(r"cmp|comprehensive metabolic panel(?: cmp)?|lfts?|hfts?"
                    r"|(?:hepatic|liver)(?: function)? (?:panel|tests?|profile)(?: lfts?| hfts?)?")
_LIVER_CORE = {"AST", "ALT", "ALKPHOS", "BILITOT", "ALBUMIN"}
_LIVER_KEYS = set(HEPATIC) | {"GGT"}
_NUMBER = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
_UNFLAGGED = re.compile(_NUMBER + r"(?:\s*(?:i?u/l|mg/dl|g/dl|g/l|[µμu]mol/l))?", re.I)
_INR = re.compile(r"(?P<op><=|≤|<)?\s*(?P<num>" + _NUMBER + r")"
                  r"(?:\s*(?:ratio|inr))?(?:\s*(?:\*|\((?:H|L|HH|LL|HIGH|LOW)\)))*", re.I)


def _below_threshold(value: str) -> bool:
    match = _INR.fullmatch(value)
    if not match:
        return False
    n = Decimal(match["num"])
    limit = Decimal("1.3")
    return 0 < n < limit or (n == limit and match["op"] == "<")


def _latest(sheet: dict, now: datetime, keys: set[str]) -> dict[str, str]:
    """One latest collection only. Never fill a partial panel with older values."""
    if "g" in sheet.get("import_warnings", {}):
        return {}
    admission = sheet.get("admission_date", "")
    candidates = []
    for row in (sheet.get("labs") or {}).get("rows", []):
        key = canonical(row["component"])
        if key in keys and eligible_time(row, now, admission=admission):
            stamp, timed = date_parts(row["date"])
            candidates.append((stamp, timed, key, row))
    if not candidates:
        return {}
    last = max(stamp for stamp, *_ in candidates)
    day = [item for item in candidates if item[0].date() == last.date()]
    if len({item[1] for item in day}) != 1:
        return {}  # Cannot order timed and date-only collections on the same day.
    results = {}
    for stamp, _, key, row in day:
        if stamp != last:
            continue
        value = row["value"].strip()
        if not row["include"] or results.setdefault(key, value) != value:
            return {}
    return results


def _cadence(frequency: str) -> str | None:
    """Use the app's recurring-order grammar plus compact active-order labels."""
    key = order_key(frequency)
    if key in {"qd am", "qd pm", "daily pm", "qday", "q am", "qpm", "q pm",
               "q.d.", "once daily", "once a day", "once per day"}:
        return "Daily"
    if key in {"twice a day", "twice per day", "2 times daily"}:
        return "BID"
    if key in {"qod", "every other day"}:
        return "Q2D"
    if re.fullmatch(r"(?:mon|tue|wed|thu|fri|sat|sun)(?:/(?:mon|tue|wed|thu|fri|sat|sun))*", key):
        return "Weekly"
    if key in {"3 times daily", "4 times daily"}:
        return "TID" if key.startswith("3") else "QID"
    short = re.fullmatch(r"q\s*([0-9]{1,4})", key)
    if short:
        key = "q" + short[1] + "h"
    return recurring_frequency("Recurring (" + key + ")")


def _at_least_daily(cadence: str) -> bool:
    if cadence in {"Daily", "Every morning", "Every evening", "Nightly",
                   "BID", "TID", "QID", "Every shift", "Q1D"}:
        return True
    interval = re.fullmatch(r"Q([0-9]+)(H|MIN)", cadence)
    return bool(interval and int(interval[1]) <= (24 if interval[2] == "H" else 1440))


class ScheduleReview:
    """Evaluate current evidence at most once per rule and handoff rendering."""

    def __init__(self, sheet: dict):
        self.sheet = sheet
        self.now = clock()

    @cached_property
    def review_cbc(self) -> bool:
        return heparin_infusion_status(self.sheet, self.now) is False

    @cached_property
    def review_coags(self) -> bool:
        return _below_threshold(_latest(self.sheet, self.now, {"INR"}).get("INR", ""))

    @cached_property
    def review_liver(self) -> bool:
        # Epic supplies abnormal flags, not pediatric reference intervals.
        values = _latest(self.sheet, self.now, _LIVER_KEYS)
        return _LIVER_CORE <= values.keys() and all(_UNFLAGGED.fullmatch(v) for v in values.values())

    def marked(self, name: str, frequency: str, duration: str) -> bool:
        if re.fullmatch(r"(?:0*1\s*(?:occurrences?|draws?|times?)|x\s*1|once|1)",
                        order_key(duration)):
            return False
        cadence = _cadence(frequency)
        if not cadence or cadence == "Morning draw":
            return False
        key = re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()
        if key in {"bmp", "basic metabolic panel", "basic metabolic panel bmp"}:
            return cadence in {"Q12H", "Q720MIN"}
        if _CBC.fullmatch(key):
            return self.review_cbc
        if _COAG.fullmatch(key):
            return _at_least_daily(cadence) and self.review_coags
        if _LIVER.fullmatch(key):
            return self.review_liver
        return False
