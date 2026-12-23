"""Combine saved rooms and current-session drafts without cross-room merging."""
from copy import deepcopy
import re
from models import validate_sheet
from medications import visible
from observations import neuro_rows, format_nutrition
from viral import viral_text
from blood_gases import latest_sample
from cbc import cbc_cards, retic_summary
from recurring_orders import selected_orders
from active_orders import active_orders_text, mechanical_prophylaxis_text
from fluid_balance import balance_text
from current_shift import current_shift_text
from bowel_movements import bowel_movement_text
from feeds import feeds_for_output
from devices import devices_text, evd_text, lumbar_drain_text
from pacemaker import pacemaker_text
from ecls import ecls_text
from code_status import code_status_text
from demographics import hospital_service_text, level_of_care_text
from diet import diet_text, diet_for_output
from nutrition_display import has_detailed_nutrition, nutrition_text
from difficult_airway import airway_summary


def room_order(room: str):
    room = room[1:] if room.startswith("P") and room[1:].isdigit() else room
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"(\d+)", room) if part)


def available_handoffs(vault: dict, drafts: dict) -> dict:
    rooms = deepcopy(vault["rooms"])
    rooms.update(deepcopy(drafts))  # An open draft is the latest displayed version.
    ready = {}
    from categories import apply_category_rules
    from empty_groups import refresh_empty_group_layout
    for room, sheet in rooms.items():
        sheet["medications"] = apply_category_rules(sheet["medications"], vault["settings"])
        refresh_empty_group_layout(sheet, vault["settings"])
        validate_sheet(sheet)
        from sbs import sbs_display_rows
        dietary = diet_for_output(sheet)
        nutrition_present = bool(nutrition_text(dietary, feeds_for_output(sheet), sheet["medications"],
                                dosing_weight=sheet["dosing_weight"], sheet=sheet)) if has_detailed_nutrition(dietary) else bool(diet_text(dietary))
        legacy_feeds_present = not has_detailed_nutrition(dietary) and bool(nutrition_text(
            {"rows": [], "enteral": [], "parenteral": []}, feeds_for_output(sheet),
            dosing_weight=sheet["dosing_weight"], sheet=sheet))
        has_gas_or_retic = "nitric_oxide_ppm" in sheet or "heliox_percent" in sheet or bool(retic_summary(sheet))
        if has_gas_or_retic or mechanical_prophylaxis_text(sheet) or active_orders_text(sheet.get("active_orders")) or hospital_service_text(sheet) or level_of_care_text(sheet) or code_status_text(sheet) or ecls_text(sheet) or bowel_movement_text(sheet) or current_shift_text(sheet) or sheet.get("ecg") or sbs_display_rows(sheet) or airway_summary(sheet) or any(sheet.get("anthropometrics", {}).values()) or sheet.get("import_warnings") or any(v.strip() for v in sheet["fields"].values()) or any(visible(r) for r in sheet["medications"]) or sheet["ventilation"] or sheet["noninvasive"] or any(r["include"] for r in sheet["vitals"]) or any(r["include"] for r in sheet["labs"]["rows"]) or sheet["labs"]["notes"] or cbc_cards(sheet["labs"], sheet["cbc"]) or latest_sample(sheet["blood_gas"])[0] or any(r["include"] for rows in sheet["neuro_vitals"].values() for r in rows) or format_nutrition(sheet["nutrition"]) or sheet["dosing_weight"] or sheet["admission_date"] or viral_text(sheet["viral_panel"]) or any(r["include"] for r in sheet["cultures"]["rows"]) or selected_orders(sheet["recurring_orders"]) or balance_text(sheet["intake_output"]) or legacy_feeds_present or devices_text(sheet) or evd_text(sheet) or lumbar_drain_text(sheet) or pacemaker_text(sheet) or nutrition_present:
            ready[room] = sheet
    return {room: ready[room] for room in sorted(ready, key=room_order)}
