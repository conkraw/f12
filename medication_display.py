"""Short display labels for scheduled and PRN doses. Source orders stay intact."""
from __future__ import annotations

import re


_NUMBER = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
_UNIT = r"(?:mcg|[uµμ]g|ng|mg|kg|g|mEq|mmol|(?:milli)?units?|IU)"
_AMOUNT = re.compile(rf"(?<![\w.]){_NUMBER}\s*{_UNIT}(?![a-z])", re.I)
_CONCENTRATION = re.compile(
    rf"(?<![\w.\-]){_NUMBER}(?:\s*-\s*{_NUMBER})?\s*{_UNIT}"
    rf"\s*/\s*(?:{_NUMBER}\s*)?(?:mL|L|g)(?![a-z])", re.I)
_PERCENT = re.compile(rf"(?<![\w.]){_NUMBER}\s*%", re.I)
_TIME_DOSE = re.compile(r"(?:/|\bper\s+)\s*(?:min(?:ute)?s?|h(?:ou)?rs?|h|days?|24h)\b", re.I)
_CONTINUOUS = re.compile(r"\bcontinuous\b|\btitrat\w*", re.I)
_PREPARATION = re.compile(r"\b(?:cream|ointment|gel|lotion|paste)\b", re.I)
_PREPARATION_AMOUNT = re.compile(rf"^{_NUMBER}\s*g(?:rams?)?\b", re.I)
_FORM = re.compile(
    r"\b(?:injections?|infusions?|syringes?|solutions?|suspensions?|tablets?|"
    r"capsules?|nebulizers?|nebulisers?|oral|elixir|syrup|prefilled|NCS|PF)\b", re.I)
_SALT_DILUENT = re.compile(r"\s+(?:in\s+)?(?:NaCl|sodium\s+chloride)\s+(?:0\.9|0\.45)\s*%", re.I)

# Only known brand aliases are removed. Unrecognized parentheses may identify
# a formulation or order qualifier, so they remain visible.
_BRANDS = {
    "norcuron": "vecuronium", "zemuron": "rocuronium",
    "versed": "midazolam", "dilaudid": "hydromorphone",
    "ativan": "lorazepam", "intensol": "lorazepam",
    "neurontin": "gabapentin", "lyrica": "pregabalin",
    "keppra": "levetiracetam", "vimpat": "lacosamide",
    "luminal": "phenobarbital", "dilantin": "phenytoin",
    "cerebyx": "fosphenytoin", "onfi": "clobazam",
    "klonopin": "clonazepam", "trileptal": "oxcarbazepine",
    "tegretol": "carbamazepine", "topamax": "topiramate",
    "zonegran": "zonisamide", "lamictal": "lamotrigine",
    "depakote": "divalproex", "depakene": "valproic acid",
    "briviact": "brivaracetam", "fycompa": "perampanel",
    "tylenol": "acetaminophen", "diuril": "chlorothiazide",
    "lasix": "furosemide", "urecholine": "bethanechol",
    "atrovent": "ipratropium", "pulmicort": "budesonide",
    "proventil": "albuterol", "ventolin": "albuterol", "proair": "albuterol",
    "viagra": "sildenafil", "revatio": "sildenafil",
    "augmentin": "amoxicillin", "klor-con": "potassium chloride",
    "vitamin d3": "cholecalciferol",
}
_PARENTHESIS = re.compile(r"\(([^()]*)\)")


def compact_order(row: dict) -> bool:
    """Require an independent dose before hiding product strength or form."""
    if row.get("infusion_mode") == "infusion" or _CONTINUOUS.search(row.get("frequency", "")):
        return False
    dose = row.get("dose", "").strip()
    if _PREPARATION.search(row.get("name", "")) and _PREPARATION_AMOUNT.match(dose):
        return False
    # Missing, volume-only and tablet/vial doses still need their preparation
    # strength. A rate or concentration in the dose field is not a bolus dose.
    return bool(_AMOUNT.match(dose) and not _CONCENTRATION.search(dose)
                and not _TIME_DOSE.search(dose))


def compact_name(name: str) -> str:
    """Remove redundant product wording without truncating ingredient names."""
    original = name

    def parenthesis(match: re.Match) -> str:
        label = re.sub(r"\s+", " ", match[1]).strip()
        if re.fullmatch(r"(?:neo\s*/\s*ped|NCS|PF)", label, re.I):
            return ""
        if _CONCENTRATION.fullmatch(label) or _PERCENT.fullmatch(label):
            return ""
        ingredient = _BRANDS.get(label.casefold())
        if ingredient and re.search(r"(?<!\w)" + re.escape(ingredient) + r"(?!\w)", original, re.I):
            return ""
        return match[0]

    name = _PARENTHESIS.sub(parenthesis, name)
    # A PRN syringe can share the drip's product label. Remove its explicitly
    # named saline diluent only when an active-drug concentration precedes it.
    if re.search(r"\binfusion\s+syringe\b", name, re.I):
        concentration = _CONCENTRATION.search(name)
        diluent = _SALT_DILUENT.search(name)
        if concentration and diluent and concentration.end() <= diluent.start():
            name = name[:diluent.start()] + name[diluent.end():]
    # Unknown qualifiers and status wrappers are not product boilerplate.
    # Apply cleanup only outside them, preserving e.g. (liposomal) and ER.
    parts = re.split(r"(\[[^\]]*\]|\([^()]*\))", name)
    for index in range(0, len(parts), 2):
        parts[index] = _FORM.sub("", _PERCENT.sub("", _CONCENTRATION.sub("", parts[index])))
    name = "".join(parts)
    name = re.sub(r"\(\s*\)", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name if re.search(r"[a-z]", name, re.I) else original


def has_named_amount(name: str) -> bool:
    """Keep a distinct title amount separate from the authoritative Dose field."""
    return bool(_AMOUNT.search(name))


def compact_route(route: str) -> str:
    return "IV" if route.casefold() == "intravenous" else route


def compact_frequency(frequency: str) -> str:
    return re.sub(r"\bq\s*(\d+(?:-\d+)?)\s*h\b", lambda match: "Q" + match[1] + "H", frequency, flags=re.I)
