"""Literal education triggers evaluated within one current eligible patient.

This module does not choose the final pager, write history, or retain patient
identifiers. The caller applies on-service settings and topic cooldowns.
"""
from __future__ import annotations

import re

from demographics import hospital_service_text, validate_hospital_service
from devices import devices_for_output, insertion_date, validate_devices
from diagnostic_triggers import diagnosis_lines, diagnostic_assertion, toxidrome_evidence
from lab_windows import clock
from note_medications import build_note_medications
from noninvasive import mode_kind, validate_noninvasive
from ventilation import mode_rule, validate_ventilation
from ventilator_modes import control_family, spec
from vitals import validate_vitals


DEFAULT_CTS_SERVICES = (
    "Ped Cardiothoracic Surgery",
    "Peds Cardiothoracic Surgery",
    "Pediatric Cardiothoracic Surgery",
)
RULE_KINDS = frozenset({"diagnosis", "medication", "ventilator_mode", "diagnosis_group", "monitoring"})


def _normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


def _validate_rule(rule: dict) -> None:
    if (not isinstance(rule, dict) or set(rule) != {"kind", "value", "match"}
            or rule["kind"] not in RULE_KINDS
            or not isinstance(rule["value"], str) or not rule["value"].strip()
            or rule["match"] not in {"exact", "contains"}):
        raise ValueError("An education matching rule is invalid.")
    if rule["kind"] == "diagnosis_group" and (rule["value"] != "overdose" or rule["match"] != "exact"):
        raise ValueError("Choose the supported overdose diagnosis group.")
    if rule["kind"] == "ventilator_mode" and rule["match"] != "exact":
        raise ValueError("Ventilator-mode education rules require an exact mode.")
    if rule["kind"] == "monitoring" and (rule["value"] != "icp_cpp" or rule["match"] != "exact"):
        raise ValueError("Choose the supported ICP / CPP monitoring trigger.")


def _eligible(sheet: dict, excluded_services: set[str], excluded_rooms: set[str]) -> bool:
    if sheet.get("room") in excluded_rooms:
        return False
    try:
        validate_hospital_service(sheet.get("hospital_service", ""))
        service = sheet["hospital_service"] if hospital_service_text(sheet) else ""
    except (KeyError, TypeError, ValueError, AttributeError):
        service = ""
    # Diagnoses, operations and cardiology labels do not establish this service.
    return _normalized(service) not in excluded_services


def canonical_education_mode(value: str) -> str:
    """Use only the app's established mode families and current support names."""
    if not isinstance(value, str) or not value.strip():
        return ""
    text = _normalized(value)
    named = {"hfnc": "HFNC", "nasal cannula": "Nasal cannula", "bipap": "BiPAP",
             "cpap": "CPAP", "nava niv": "NAVA NIV", "avaps niv": "AVAPS NIV"}
    if text in named:
        return named[text]
    known = spec(value)
    if known and known[2]:
        return mode_kind(value) or known[0]
    if mode_rule(value) != "included":
        return ""
    return control_family(value) or (known[0] if known else text)


def _current_modes(sheet: dict, warnings: dict) -> set[str]:
    if any(key in warnings for key in ("c", "d", "cd")):
        return set()
    ventilation = sheet.get("ventilation")
    noninvasive = sheet.get("noninvasive", [])
    try:
        validate_ventilation(ventilation)
        validate_noninvasive(noninvasive)
    except (KeyError, TypeError, ValueError, AttributeError):
        return set()
    modes = set()
    if ventilation:
        if mode_rule(ventilation["mode"]) != "included":
            return set()
        history = ventilation.get("mode_history")
        if history is not None and not history["latest_confirmed"]:
            return set()
        if "sbs_vent_mode" in sheet and not str(sheet.get("sbs_vent_mode") or "").strip():
            return set()
        modes.add(canonical_education_mode(ventilation["mode"]))
    for item in noninvasive:
        if item["flow_inferred"] or item["pressure_inferred"]:
            continue
        modes.add(canonical_education_mode(item["device"]))
    return modes - {""}


def has_icp_cpp_monitoring(sheet: dict, *, settings=None, as_of=None) -> bool:
    """Recognize current structured pressure readings or an ICP monitor/EVD.

    The note selector has a different priority order, including TBI before ICP.
    Reuse its source guards without using the selected note template as a fact.
    M readings have no timestamps, so no observation date or cutoff is invented.
    Positive diagnosis or free-text mentions never establish this trigger.
    """
    from note_neuro import _assertion, _current_icp, _device_evidence, _PATTERNS, _statements

    if not isinstance(sheet, dict) or not isinstance(sheet.get("import_warnings", {}), dict):
        return False
    try:
        instant = clock(as_of)
        current = dict(sheet)
        device_lines = []
        for section, field in (("u", "devices"), ("v", "neuro_devices")):
            data = devices_for_output(sheet, section)
            validate_devices(data, section)
            rows = [row for row in (data or {}).get("rows", [])
                    if not row["date"] or insertion_date(row["date"]) <= instant.date()]
            current[field] = {"rows": rows} if data is not None else None
            device_lines.extend(row["label"] + " " + row["status"] for row in rows
                                if row["include"] and row["kind"] in {"EVD", "ICP monitor"})
        lines = _statements(current, settings) + device_lines
        # Include CPP in the same explicit stopped-monitoring guard used for ICP.
        monitoring = re.compile(_PATTERNS["icp"].pattern +
                                r"|\b(?:CPP|cerebral\s+perfusion\s+pressure)\s+monitor(?:ing)?\b", re.I)
        if any(_assertion(line, match, "icp") == "negative"
               for line in lines for match in monitoring.finditer(line)):
            return False
        devices = _device_evidence(current)
        if devices["icp"]:
            return True
        rows = (current.get("neuro_vitals") or {}).get("m", [])
        validate_vitals(rows)
        if any(row["section"] != "Neurologic" for row in rows):
            return False
        return _current_icp(current, devices, lines)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _patient_facts(sheet: dict, settings, now) -> dict:
    warnings = sheet.get("import_warnings", {})
    if not isinstance(warnings, dict):
        return {"diagnoses": [], "overdose": False, "medications": [], "modes": set(), "icp_cpp": False}
    diagnoses = diagnosis_lines(sheet, settings) if "a" not in warnings else []
    names = []
    if "b" not in warnings:
        try:
            names = [entry["source_name"] for entry in build_note_medications(sheet, as_of=now)["entries"]
                     if entry["active"]]
        except (KeyError, TypeError, ValueError, AttributeError):
            names = []
    return {"diagnoses": diagnoses,
            "overdose": bool(toxidrome_evidence(sheet, settings)) if "a" not in warnings else False,
            "medications": names, "modes": _current_modes(sheet, warnings),
            "icp_cpp": has_icp_cpp_monitoring(sheet, settings=settings, as_of=now)}


def _diagnosis_matches(lines: list[str], value: str, match_type: str) -> bool:
    pattern = re.compile(re.escape(_normalized(value)))
    states = set()
    for line in lines:
        text = _normalized(line)
        matches = ([pattern.fullmatch(text)] if match_type == "exact" else pattern.finditer(text))
        for match in matches:
            if match is not None:
                states.add(diagnostic_assertion(text, match))
    return "negative" not in states and bool(states & {"positive", "uncertain"})


def _matches(rule: dict, facts: dict) -> bool:
    if rule["kind"] == "monitoring":
        return facts["icp_cpp"]
    if rule["kind"] == "diagnosis_group":
        return facts["overdose"]
    if rule["kind"] == "diagnosis":
        return _diagnosis_matches(facts["diagnoses"], rule["value"], rule["match"])
    if rule["kind"] == "ventilator_mode":
        mode = canonical_education_mode(rule["value"])
        return bool(mode) and mode in facts["modes"]
    value = _normalized(rule["value"])
    return any(value == _normalized(name) if rule["match"] == "exact"
               else value in _normalized(name) for name in facts["medications"])


def matching_topic_ids(topics, sheets, *, settings=None,
                       excluded_services=DEFAULT_CTS_SERVICES, excluded_rooms=(),
                       as_of=None) -> list[str]:
    """Return ordered topic IDs matched by at least one eligible patient.

    ``all`` applies inside each patient. It never combines evidence from
    different patients. Blank rule lists do not match automatically. Diagnosis
    and medication exact/contains tests use case-insensitive literal text.
    Mode rules use exact canonical modes, without reading historical settings.
    Monitoring rules require included current measurements or monitoring devices.
    """
    if not isinstance(topics, (list, tuple)) or not isinstance(sheets, (list, tuple)):
        raise ValueError("Education matching requires topic and handoff lists.")
    if any(not isinstance(sheet, dict) for sheet in sheets):
        raise ValueError("An education handoff is invalid.")
    if (isinstance(excluded_services, str) or isinstance(excluded_rooms, str)
            or any(not isinstance(value, str) for value in excluded_services)
            or any(not isinstance(value, str) for value in excluded_rooms)):
        raise ValueError("Education exclusions must be lists of recorded services or rooms.")
    services = {_normalized(value) for value in excluded_services if value.strip()}
    rooms = set(excluded_rooms)
    now = clock(as_of)
    facts = [_patient_facts(sheet, settings, now) for sheet in sheets if _eligible(sheet, services, rooms)]
    matched = []
    for topic in topics:
        if (not isinstance(topic, dict) or not isinstance(topic.get("id"), str) or not topic["id"]
                or type(topic.get("enabled")) is not bool):
            raise ValueError("An education topic is invalid.")
        if not topic["enabled"]:
            continue
        rules, mode = topic.get("rules"), topic.get("match_mode")
        if not isinstance(rules, list) or mode not in {"any", "all"}:
            raise ValueError("An education topic has invalid matching settings.")
        for rule in rules:
            _validate_rule(rule)
        if not rules:
            continue
        combine = all if mode == "all" else any
        if any(combine(_matches(rule, patient) for rule in rules) for patient in facts):
            if topic["id"] not in matched:
                matched.append(topic["id"])
    return matched
