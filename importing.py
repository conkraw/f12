"""One-click A/B/C/D/E/F/G/I/K/L/M/N/O/P/Q/R/S/T import with independent section recovery and explicit retained-data warnings."""
from __future__ import annotations
from categories import apply_category_rules
from copy import deepcopy
import re
from dataclasses import dataclass, field
from models import new_sheet, validate_sheet, apply_diagnoses, apply_medications, apply_respiratory, ValidationError
from parser import parse_smartphrase, SECTION_NAMES, MAX_PASTE
from medications import parse_medications
from infusions import apply_infusion_rules
from noninvasive import parse_respiratory
from nitric_oxide import parse_nitric_oxide
from heliox import parse_heliox
from labs import parse_labs, is_lactate, is_numeric_lactate
from vitals import parse_vitals
from observations import parse_neuro, parse_nutrition
from cultures import parse_cultures
from demographics import parse_admission
from anthropometrics import empty_anthropometrics, extract_anthropometrics
from circumferences import parse_circumferences
from head_circumference import record_age_as_of
from viral import parse_viral_panel
from blood_gases import parse_gases
from cbc import parse_cbc, cbc_component
from recurring_orders import parse_orders, selected_orders
from io_sources import select_balance_source
from current_shift import parse_current_shift
from bowel_movements import parse_bowel_movement
from feeds import parse_feeds
from devices import evd_order_unlinked, parse_devices
from pacemaker import parse_pacemaker
from diet import parse_diet
from ecg import parse_ecg
from ecls import parse_ecls
from code_status import parse_code_status
from prn_counts import parse_prn
from airway_clearance_devices import parse_airway_clearance_devices
from active_orders import parse_active_orders
from fen_gi import apply_gi_rules
from medication_groups import apply_group_rules
from import_review import diagnostic, diagnostic_text

SUPPORTED_SECTIONS = tuple("abcdefghiklmnopqrstuvwxyz") + ("ab", "ac", "ad", "ae", "af", "ag", "ah")


@dataclass
class ImportResult:
    sheet: dict | None = None
    errors: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    imported: list[str] = field(default_factory=list)
    diagnostics: list[dict] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _attach_current_feeds(diet: dict, feeds: dict | None, *, refine_routes: bool) -> None:
    """Link only the feeding rows supplied with this dietary snapshot.

    A post-pyloric order can be labelled NJ/ND only when the same paste has
    an unambiguous corroborating tube. Match formulas first, then a unique
    compatible route. The dietary formula and rate remain authoritative.
    Previously retained feeding data must not establish a new route.
    """
    rows = feeds['rows'] if feeds else []
    diet['recorded_feed_ids'] = [row['id'] for row in rows]
    if not refine_routes:
        return
    from nutrition_display import recorded_feed_matches
    current = [row for row in rows if row['include']]
    matches = recorded_feed_matches(diet['enteral'], current)
    for order_index, feed_index in matches.items():
        order, recorded = diet['enteral'][order_index], current[feed_index]
        if order['method'] == 'Post-pyloric' and recorded['method'] in ('NJ', 'ND'):
            order['method'] = recorded['method']


def import_sections(sheet: dict, text: str, settings: dict, *, respiratory_first_reported: bool = False) -> ImportResult:
    out = ImportResult()
    if not isinstance(text, str) or not text.strip():
        out.errors.append("Paste the SmartPhrase first.")
        return out
    if len(text) > MAX_PASTE:
        out.errors.append("The paste is too large. Use one room at a time.")
        return out
    parsed = parse_smartphrase(text)
    relevant = set(SUPPORTED_SECTIONS) & (set(parsed.blocks) | parsed.invalid)
    if not relevant:
        out.errors.append("No supported block was found. Use paired A, B, C, D, E, F, G, H, I, K, L, M, N, O, P, Q, R, S, T, U, V, W, X, Y, Z, AB, AC, AD, AE, AF, AG or AH dividers.")
        return out
    # Repeated paired sections can mean two patients were pasted together.
    # That document-wide identity ambiguity cannot be repaired by partial import.
    if any(message.startswith("More than one ") for message in parsed.issues):
        out.errors.append("Repeated sections may contain more than one patient. Nothing was changed.")
        out.diagnostics.append(diagnostic('document', 'document_rejected', action='nothing_changed'))
        return out
    out.notices.extend(parsed.issues)
    # Keep the totals separate from the H current-shift parser. In particular,
    # a present-but-empty S must not erase an explicit 24-hour summary in H.
    balance_selection = select_balance_source(parsed.blocks, parsed.invalid)
    candidate = deepcopy(sheet)
    # New medication rows must not reuse PCA settings from an older AH report.
    # Other active-order flags retain their existing partial-import behavior.
    if ("b" in parsed.blocks or "b" in parsed.invalid) and not (
            "ah" in parsed.blocks or "ah" in parsed.invalid):
        active = candidate.get("active_orders")
        if isinstance(active, dict) and active.pop("pca_settings", None):
            out.notices.append("PCA settings were cleared because this medication update has no Active Orders section.")
    # An order belongs to the EVD in the same device snapshot.
    if ("v" in parsed.blocks or "v" in parsed.invalid) and not (
            "ah" in parsed.blocks or "ah" in parsed.invalid):
        active = candidate.get("active_orders")
        if isinstance(active, dict):
            active.pop("evd_setting", None)
    # A new I/O snapshot without AC cannot refresh a previous 24-hour BM claim.
    # A limited non-I/O update retains the original snapshot, as other sections do.
    if ({"h", "s"} & (set(parsed.blocks) | parsed.invalid)) and not (
            "ac" in parsed.blocks or "ac" in parsed.invalid):
        if candidate.get("bowel_movement") is not None:
            candidate.pop("bowel_movement", None)
            out.notices.append("Prior BM status was cleared because the new source snapshot has no AC stool block.")
    def reject(group, code='section_parse_failed', line=0):
        nonlocal candidate
        if group == 'a':
            # A failed new A snapshot must not keep the previous service or care level.
            candidate.pop('hospital_service', None)
            candidate.pop('level_of_care', None)
        if group == 'cd':
            candidate.pop('nitric_oxide_ppm', None)
            candidate.pop('heliox_percent', None)
        if group == 'h':
            # Never restore an old shift after a failed new H import, including
            # after acknowledgment of the import warning.
            candidate['current_shift'] = None
        if group == 'ac':
            # Failed source data is not No, and must not leave yesterday's Yes.
            candidate['bowel_movement'] = None
        if group == 'ad':
            # A failed new circuit snapshot must not retain old support settings.
            candidate['ecls'] = None
        if group == 'ae':
            # A failed status import must not present a prior resuscitation order.
            candidate['code_status'] = ''
        if group == 'af':
            candidate['prn'] = None
        if group == 'ag':
            # A failed current table must not continue displaying old devices.
            candidate['airway_clearance_devices'] = []
        if group == 'ah':
            # An unreadable active-order snapshot is unknown, not a negative
            # CAPD-order finding and not permission to display a previous list.
            candidate['active_orders'] = None
        if group == 'i':
            # A rejected current measurement block must not keep prior girths.
            candidate.pop('circumferences', None)
        item = diagnostic(group, code,
                          action='active_orders_hidden' if group == 'ah' else 'airway_clearance_devices_hidden' if group == 'ag' else 'prn_hidden' if group == 'af' else 'code_status_hidden' if group == 'ae' else 'ecls_hidden' if group == 'ad' else 'bowel_movement_hidden' if group == 'ac' else 'current_shift_hidden' if group == 'h' else 'orders_hidden' if group == 'r' else 'feeds_hidden' if group == 't' else 'devices_hidden' if group == 'u' else 'neuro_devices_hidden' if group == 'v' else 'pacemaker_hidden' if group == 'w' else 'diet_hidden' if group in ('x', 'ab') else 'ecg_hidden' if group == 'z' else 'not_updated', line=line)
        candidate['import_warnings'][group] = [item]
        out.diagnostics.append(item)
        if group not in out.skipped:
            out.skipped.append(group)

    for letter in SUPPORTED_SECTIONS:
        group = 'cd' if letter in 'cd' else letter
        # Detailed dietary orders replace the abbreviated X summary for this
        # snapshot. A malformed AB block must not silently fall back to X.
        if letter == 'x' and ('ab' in parsed.blocks or 'ab' in parsed.invalid):
            continue
        if letter == 'd' and ('c' in parsed.blocks or 'c' in parsed.invalid):
            continue
        if letter in 'cd' and set('cd') & parsed.invalid:
            out.errors.append('Respiratory support: check the C/D dividers. This section was not updated.')
            reject('cd', 'section_boundary')
            continue
        if letter in parsed.invalid:
            out.errors.append("Check the " + SECTION_NAMES[letter] + " dividers. This section was not updated.")
            reject(group, "section_boundary")
            continue
        if letter not in parsed.blocks and not (letter == "s" and balance_selection.source):
            continue
        before = deepcopy(candidate)
        error_count, import_count = len(out.errors), len(out.imported)
        recoveries = []
        failure_code = "section_parse_failed"
        try:
            if letter == "a":
                if parsed.diagnosis_error:
                    out.errors.append(parsed.diagnosis_error)
                    continue
                previous_service = candidate.pop("hospital_service", "")
                if parsed.hospital_service:
                    candidate["hospital_service"] = parsed.hospital_service
                    out.imported.append("Hospital Service")
                elif parsed.hospital_service_present or previous_service:
                    out.imported.append("Hospital Service display cleared")
                previous_level = candidate.pop("level_of_care", "")
                if parsed.level_of_care:
                    candidate["level_of_care"] = parsed.level_of_care
                    out.imported.append("Level of Care")
                elif parsed.level_of_care_present or previous_level:
                    out.imported.append("Level of Care display cleared")
                if parsed.demographics:
                    candidate.setdefault("anthropometrics", empty_anthropometrics()).update(parsed.demographics)
                    record_age_as_of(candidate, parsed.demographics)
                    out.imported.append("age / sex")
                if parsed.diagnoses:
                    candidate = apply_diagnoses(candidate, "\n".join(parsed.diagnoses), settings["diagnoses_destination"])
                    out.imported.append("Diagnoses")
            elif letter == "b":
                meds = parse_medications(parsed.blocks[letter], settings["medication_mappings"], settings.get("medication_visibility", []))
                if meds.error:
                    out.errors.extend([meds.error] + meds.issues)
                    continue
                candidate = apply_medications(candidate, apply_group_rules(apply_gi_rules(apply_infusion_rules(meds.rows, settings.get("medication_infusions", [])), settings.get("medication_gi_groups", [])), settings.get("medication_groups", [])))
                candidate["medications"] = apply_category_rules(candidate["medications"], settings)
                out.imported.append(str(len(meds.rows)) + " medication orders")
            elif letter in "cd":
                if letter == "d" and ("c" in parsed.blocks or "c" in parsed.invalid):
                    continue  # C and D are interpreted together, once.
                if set("cd") & parsed.invalid:
                    continue  # The invalid divider is reported by the loop.
                vent = parse_respiratory(parsed.blocks.get("c"), parsed.blocks.get("d"),
                                         first_reported_only=respiratory_first_reported)
                if vent.error:
                    out.errors.append(vent.error)
                    continue
                candidate = apply_respiratory(candidate, vent.invasive, vent.devices)
                no_set = parse_nitric_oxide(parsed.blocks.get("c"))
                if no_set is not None:
                    candidate["nitric_oxide_ppm"] = no_set
                    if not no_set:
                        out.notices.append("Nitric oxide is listed but its setpoint is missing or conflicting. Check the current setting in Epic.")
                heliox = parse_heliox(parsed.blocks.get("c"))
                if heliox is not None:
                    candidate["heliox_percent"] = heliox
                    if not heliox:
                        out.notices.append("Heliox is listed without a clear mixture. Check Heliox Percent in Epic.")
                source_fields = vent.source_fields
                candidate['sbs_vent_mode'] = ('' if source_fields.get('on', '').casefold() in ('no', 'off', 'false')
                                              else source_fields.get('mode', ''))
                out.notices.extend(vent.issues)
                has_support = vent.invasive or vent.devices or no_set is not None or heliox is not None
                out.imported.append("respiratory support" if has_support else "respiratory display cleared")
            elif letter == "e":
                vitals = parse_vitals(parsed.blocks[letter])
                if vitals.error:
                    out.errors.append(vitals.error)
                    continue
                candidate["vitals"] = vitals.rows
                out.notices.extend(vitals.issues)
                out.imported.append("vital signs")
            elif letter == "f":
                cultures = parse_cultures(parsed.blocks[letter])
                if cultures.error:
                    out.errors.append(cultures.error)
                    continue
                candidate["cultures"] = cultures.data
                out.notices.extend(cultures.issues)
                out.imported.append("cultures" if cultures.data["rows"] else "culture display cleared")
            elif letter == "g":
                labs = parse_labs(parsed.blocks[letter])
                if labs.error:
                    out.errors.append(labs.error)
                    continue
                candidate["labs"] = labs.data
                unusable = [r for r in labs.data["rows"] if is_lactate(r["component"]) and not is_numeric_lactate(r["value"])]
                if unusable:
                    out.notices.append("Nonnumeric lactate entries were retained in Labs / Vitals but excluded from the earliest/latest level selection.")
                out.notices.extend(labs.issues)
                out.imported.append("laboratory results")
            elif letter == "i":
                circumferences = parse_circumferences(parsed.blocks[letter])
                measurements = extract_anthropometrics(circumferences.remainder)
                if measurements.error:
                    out.errors.append(measurements.error)
                    continue
                nutrition = parse_nutrition(measurements.remainder)
                if nutrition.error:
                    out.errors.append(nutrition.error)
                    continue
                attrs = dict(candidate.get("anthropometrics", empty_anthropometrics()))
                # A full I import clears previous BMI/height/BSA/measurement
                # ages when absent. An explicit age in this paste's successfully
                # imported A block is current input, not a retained old value.
                # General age/sex can be set independently in N or manually.
                for key in ("bmi", "height", "bsa"):
                    attrs[key] = measurements.values.get(key, "")
                for age_key in ('bmi_age', 'hc_age'):
                    attrs.pop(age_key, None)
                    if age_key in parsed.demographics and 'a' not in out.skipped:
                        attrs[age_key] = parsed.demographics[age_key]
                attrs.update(measurements.values)
                record_age_as_of(candidate, measurements.values)
                if any(attrs.values()) or "anthropometrics" in candidate:
                    candidate["anthropometrics"] = attrs
                candidate["nutrition"] = nutrition.data
                candidate["dosing_weight"] = nutrition.dosing_weight
                if any(circumferences.data.values()) or 'circumferences' in candidate:
                    candidate['circumferences'] = circumferences.data
                out.notices.extend(circumferences.issues)
                out.notices.extend(nutrition.issues)
                out.imported.append("weight / dosing weight / Z-score" if nutrition.data or nutrition.dosing_weight else "weight display cleared")
            elif letter == "n":
                measurements = extract_anthropometrics(parsed.blocks[letter])
                if measurements.error:
                    out.errors.append(measurements.error)
                    continue
                admission = parse_admission(measurements.remainder)
                if admission.error:
                    out.errors.append(admission.error)
                    continue
                if measurements.values:
                    candidate.setdefault("anthropometrics", empty_anthropometrics()).update(measurements.values)
                    record_age_as_of(candidate, measurements.values)
                candidate["admission_date"] = admission.date
                out.imported.append("admission date" if admission.date else "admission date cleared")
            elif letter == "o":
                viral = parse_viral_panel(parsed.blocks[letter])
                if viral.error:
                    out.errors.append(viral.error)
                    continue
                candidate["viral_panel"] = viral.data
                out.notices.extend(viral.issues)
                out.imported.append("respiratory viral panel")
            elif letter == "p":
                gas = parse_gases(parsed.blocks[letter])
                if gas.error:
                    out.errors.append(gas.error)
                    continue
                candidate["blood_gas"] = gas.data
                out.notices.extend(gas.issues)
                out.imported.append("latest blood gas" if gas.data["samples"] else "blood gas display cleared")
            elif letter == "q":
                cbc = parse_cbc(parsed.blocks[letter])
                if cbc.error:
                    out.errors.append(cbc.error)
                    continue
                candidate["cbc"] = cbc.data
                recoveries = cbc.diagnostics[:100]
                out.notices.extend(cbc.issues)
                if any(cbc_component(row["component"]) == "RETICNUM" for row in cbc.data["rows"]):
                    out.imported.append("Q labs including absolute reticulocyte count")
                else:
                    out.imported.append("CBC and latest ANC / ALC" if cbc.data["rows"] else "CBC display cleared")
            elif letter == "r":
                orders = parse_orders(parsed.blocks[letter])
                if orders.error:
                    out.errors.append(orders.error)
                    continue
                candidate["recurring_orders"] = orders.data
                out.notices.extend(orders.issues)
                count = len(selected_orders(orders.data))
                out.imported.append(str(count) + " recurring lab/imaging orders" if count else "recurring lab/imaging orders cleared")
            elif letter == "h":
                shift = parse_current_shift(parsed.blocks[letter])
                if shift.error:
                    out.errors.append(shift.error)
                    continue
                candidate["current_shift"] = shift.data
                out.notices.extend(shift.issues)
                if shift.issues:
                    recoveries = [diagnostic('h', 'current_shift_incomplete', action='row_omitted')]
                out.imported.append("current-shift outputs" if shift.data else "current-shift display cleared")
            elif letter == "s":
                balance = balance_selection.result
                if balance.error:
                    out.errors.append(balance.error)
                    continue
                candidate["intake_output"] = balance.data
                out.notices.extend(balance.issues)
                out.imported.append("intake / output totals" if balance.data else "intake / output display cleared")
            elif letter == "t":
                feeds = parse_feeds(parsed.blocks[letter])
                if feeds.error:
                    out.errors.append(feeds.error)
                    continue
                candidate["feeds"] = feeds.data
                recoveries = feeds.diagnostics
                out.notices.extend(feeds.issues)
                out.imported.append("feeds" if feeds.data else "feeds display cleared")
            elif letter in "uv":
                detected = parse_devices(parsed.blocks[letter], letter)
                if detected.error:
                    out.errors.append(detected.error)
                    continue
                candidate["devices" if letter == "u" else "neuro_devices"] = detected.data
                recoveries = detected.diagnostics
                out.notices.extend(detected.issues)
                out.imported.append(SECTION_NAMES[letter] if detected.data else SECTION_NAMES[letter] + " display cleared")
            elif letter == "w":
                pacing = parse_pacemaker(parsed.blocks[letter])
                if pacing.error:
                    out.errors.append(pacing.error)
                    continue
                candidate["pacemaker"] = pacing.data
                recoveries = pacing.diagnostics
                out.notices.extend(pacing.issues)
                out.imported.append("pacemaker" if pacing.data else "pacemaker display cleared")
            elif letter in ("x", "ab"):
                diet = parse_diet(parsed.blocks[letter], detailed=letter == "ab")
                if diet.error:
                    out.errors.append(diet.error)
                    continue
                if 'enteral' in diet.data:
                    current_feeds = candidate['feeds'] if 't' in parsed.blocks and 't' not in out.skipped else None
                    _attach_current_feeds(diet.data, current_feeds, refine_routes=True)
                candidate["diet"] = diet.data
                recoveries = [dict(item, section=group) for item in diet.diagnostics]
                out.notices.extend(diet.issues)
                populated = any(diet.data.get(name) for name in ('rows', 'enteral', 'parenteral'))
                out.imported.append("dietary orders" if populated and 'enteral' in diet.data else "diet" if populated else "diet display cleared")
            elif letter == "ac":
                bowel = parse_bowel_movement(parsed.blocks[letter])
                if bowel.error:
                    out.errors.append(bowel.error)
                    continue
                candidate["bowel_movement"] = bowel.data
                out.notices.extend(bowel.issues)
                out.imported.append("BM status (24 hours)")
            elif letter == "ad":
                ecls = parse_ecls(parsed.blocks[letter])
                if ecls.error:
                    out.errors.append(ecls.error)
                    continue
                candidate["ecls"] = ecls.data
                out.notices.extend(ecls.issues)
                if ecls.issues:
                    recoveries = [diagnostic("ad", "ecls_incomplete", action="field_unknown")]
                out.imported.append("ECLS settings" if ecls.data else "ECLS display cleared")
            elif letter == "ae":
                status = parse_code_status(parsed.blocks[letter])
                if status.error:
                    out.errors.append(status.error)
                    continue
                candidate["code_status"] = status.value
                out.imported.append("code status" if status.value else "code status cleared")
            elif letter == "af":
                prn = parse_prn(parsed.blocks[letter])
                if prn.error:
                    out.errors.append(prn.error)
                    continue
                candidate["prn"] = prn.data
                out.notices.extend(prn.issues)
                out.imported.append("Automatic paralytic PRN counts" if prn.data else "PRN display cleared")
            elif letter == "ag":
                clearance = parse_airway_clearance_devices(parsed.blocks[letter])
                if clearance.error:
                    out.errors.append(clearance.error)
                    continue
                candidate["airway_clearance_devices"] = clearance.devices
                out.imported.append("airway clearance devices" if clearance.devices else "airway clearance device display cleared")
            elif letter == "ah":
                active = parse_active_orders(parsed.blocks[letter])
                if active.error:
                    out.errors.append(active.error)
                    continue
                if "evd_setting" in active.data and evd_order_unlinked(parsed.blocks, parsed.invalid, candidate):
                    active.data.pop("evd_setting")
                candidate["active_orders"] = active.data
                out.notices.extend(active.issues)
                count = len(active.data["rows"])
                out.imported.append(str(count) + " active lab/imaging orders and CAPD order status")
            elif letter == "z":
                ecg = parse_ecg(parsed.blocks[letter])
                if ecg.error:
                    out.errors.append(ecg.error)
                    continue
                candidate["ecg"] = ecg.data
                out.notices.extend(ecg.issues)
                out.imported.append("ECG / QTc" if ecg.data else "QTc display cleared")
            elif letter == "k":
                from sbs import parse_sbs, snapshot_reference
                snapshot_at, snapshot_kind = snapshot_reference(parsed.blocks)
                observation = parse_sbs(parsed.blocks[letter], window_as_of=snapshot_at, window_reference=snapshot_kind)
                if observation.error:
                    out.errors.append(observation.error)
                    continue
                candidate["neuro_vitals"]["k"] = observation.targets
                # A dated target can contain only last_available. An explicitly
                # empty K block must also clear old SBS and display None.
                candidate["sbs_observations"] = observation.data
                out.notices.extend(observation.issues)
                has_sbs = bool(observation.data["readings"] or observation.data.get("last_available"))
                out.imported.append("Dated SBS" if has_sbs else "SBS display cleared")
            elif letter in "lmy":
                observations = parse_neuro(parsed.blocks[letter], letter)
                if observations.error:
                    out.errors.append(observations.error)
                    continue
                candidate["neuro_vitals"][letter] = observations.rows
                out.notices.extend(observations.issues)
                out.imported.append(SECTION_NAMES[letter] if observations.rows else SECTION_NAMES[letter] + " display cleared")
            validate_sheet(candidate)
        except (ValidationError, ValueError) as exc:
            out.errors.append(str(exc))
        except Exception:
            # Do not log the exception body, source text or stack locals.
            failure_code = 'parser_exception'
            out.errors.append('An unexpected parser problem occurred in this section.')
        finally:
            if len(out.errors) > error_count:
                candidate = before
                del out.imported[import_count:]
                if group == 'r' and failure_code == 'section_parse_failed':
                    message = ' '.join(out.errors[error_count:]).lower()
                    failure_code = ('orders_count' if 'occurrence' in message else
                                    'orders_timing' if 'timing' in message else 'orders_structure')
                match = re.search(r"(?:row|line) (\d+)", out.errors[error_count], re.I)
                reject(group, failure_code, int(match.group(1)) if match else 0)
                for index in range(error_count, len(out.errors)):
                    message = out.errors[index].replace('Nothing was imported.', '').replace('Nothing has been applied.', '')
                    out.errors[index] = SECTION_NAMES[letter] + ': ' + message.strip() + ' Only this section was skipped.'
            elif len(out.imported) > import_count:
                if group in ('x', 'ab'):
                    candidate['import_warnings'].pop('x', None)
                    candidate['import_warnings'].pop('ab', None)
                candidate['import_warnings'].pop(group, None)
                if recoveries:
                    candidate['import_warnings'][group] = recoveries
                    out.diagnostics.extend(recoveries)
    from empty_groups import refresh_empty_group_layout
    # A later explicit T-only update makes those newly supplied feeding rows
    # available without borrowing a route for an older dietary order.
    if ('t' in parsed.blocks and 't' not in out.skipped
            and not ({'x', 'ab'} & (set(parsed.blocks) | parsed.invalid))
            and isinstance(candidate.get('diet'), dict) and 'enteral' in candidate['diet']):
        _attach_current_feeds(candidate['diet'], candidate['feeds'], refine_routes=False)
    refresh_empty_group_layout(candidate, settings)
    validate_sheet(candidate)
    out.sheet = candidate
    return out


def import_replacement(room: str, text: str, settings: dict, *, respiratory_first_reported: bool = False) -> ImportResult:
    """Build a whole-room replacement using only the new source and settings.

    The application must use this entry point, not import_sections(existing,
    ...). It deliberately accepts no previous patient record. The low-level
    section parser remains available for parser tests and internal composition.
    A fresh sheet identity also prevents prior editor widgets and problem-review
    decisions from being applied to the newly imported record.
    """
    result = import_sections(new_sheet(room), text, settings,
                             respiratory_first_reported=respiratory_first_reported)
    if result.sheet is None:
        return result
    if not result.imported:
        result.sheet = None
        result.errors.append(
            "No supported section could be imported. The previous handoff was not replaced.")
        return result
    # Recovery is limited to the NEW paste. No prior patient values exist in
    # this record, so do not describe failed sections as retained/hidden data.
    omitted_actions = {"not_updated", "orders_hidden", "feeds_hidden",
                       "devices_hidden", "neuro_devices_hidden", "pacemaker_hidden",
                       "diet_hidden", "ecg_hidden", "current_shift_hidden",
                       "bowel_movement_hidden", "ecls_hidden", "code_status_hidden", "prn_hidden",
                       "airway_clearance_devices_hidden", "active_orders_hidden"}
    for entries in result.sheet.get("import_warnings", {}).values():
        for item in entries:
            if item["section"] in result.skipped and item["action"] in omitted_actions:
                item["action"] = "not_imported"
    for item in result.diagnostics:
        if item["section"] in result.skipped and item["action"] in omitted_actions:
            item["action"] = "not_imported"
    result.notices.insert(0,
        "This handoff uses only the newly pasted SmartPhrase. Previous patient "
        "information, manual notes and missing sections were not carried forward.")
    validate_sheet(result.sheet)
    return result
