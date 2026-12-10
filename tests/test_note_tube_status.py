"""Synthetic current nursing evidence for GT and GJ note phrases."""
from copy import deepcopy
from datetime import datetime
import unittest

from devices import parse_devices
from diet import parse_diet
from feeds import feeding_method, parse_feeds
from import_review import diagnostic
from importing import import_replacement, import_sections
from lab_windows import EASTERN, display_clock
from medications import parse_medications
from models import new_sheet, new_vault, validate_sheet
from note_tube_status import nursing_tube_records


NOW = datetime(2026, 12, 10, 9, 0, tzinfo=EASTERN)
GT = "gastrostomy_dependence"
GJ = "gastrojejunostomy_dependence"


def parsed(parser, source, **kwargs):
    result = parser(source, **kwargs)
    assert not result.error, result.error
    return result.data


def paired(letter, source):
    marker = letter * 8
    return marker + "\n" + source + "\n" + marker + "\n"


def records(sheet):
    with display_clock(NOW):
        return nursing_tube_records(sheet)


def ids(sheet):
    return {row["id"] for row in records(sheet)}


def diet_route(route, prefix=""):
    return parsed(parse_diet, "Dietary Orders:\n" + prefix + "Infant tube feeding\nRoute: " + route)


class NursingTubeRecordsTests(unittest.TestCase):
    def test_current_device_is_enough_during_npo_and_preserves_old_insertion_date(self):
        sheet = new_sheet("R9001")
        sheet["devices"] = parsed(parse_devices, "Gastrostomy 12/01/2020 14 Fr - Status: Clamped")
        sheet["diet"] = parsed(parse_diet, "NPO except medications")
        before = deepcopy(sheet)
        self.assertEqual(ids(sheet), {GT})
        self.assertEqual(set(records(sheet)[0]), {"id", "state", "line"})
        self.assertEqual(records(sheet)[0]["state"], "positive")
        self.assertIn("GT 14 Fr", records(sheet)[0]["line"])
        self.assertEqual(sheet, before)
        validate_sheet(sheet)

    def test_u_and_v_device_sources_and_explicit_peg_types(self):
        for section, field in (("u", "devices"), ("v", "neuro_devices")):
            for label, expected in (("Gastrostomy", GT), ("PEG", GT),
                                    ("Gastrojejunostomy", GJ), ("PEG-J", GJ)):
                with self.subTest(section=section, label=label):
                    sheet = new_sheet("R9001")
                    sheet[field] = parsed(parse_devices, label + " 14 Fr", section=section)
                    self.assertEqual(ids(sheet), {expected})

    def test_explicit_combined_gj_and_its_gastric_port_do_not_add_gt(self):
        for label in ("GJ gastric port", "Gastrostomy (gastric port of GJ tube)",
                      "Gastrostomy/Enterostomy Gastrostomy-jejunostomy 14 Fr LUQ"):
            with self.subTest(label=label):
                self.assertEqual(feeding_method(label), "GJ")
                sheet = new_sheet("R9001")
                sheet["devices"] = parsed(parse_devices, label)
                self.assertEqual(ids(sheet), {GJ})
                sheet["devices"] = None
                sheet["feeds"] = parsed(parse_feeds, label + " - Tube Feeding:")
                self.assertEqual(ids(sheet), {GJ})
                sheet["feeds"] = None
                sheet["diet"] = diet_route(label)
                self.assertEqual(ids(sheet), {GJ})

    def test_separate_gt_and_nasal_or_jejunal_tubes_do_not_become_gj(self):
        for other in ("Nasojejunal", "Jejunostomy"):
            with self.subTest(other=other):
                sheet = new_sheet("R9001")
                sheet["devices"] = parsed(parse_devices, "Gastrostomy 14 Fr\n" + other + " 10 Fr")
                self.assertEqual(ids(sheet), {GT})
                sheet["devices"] = None
                sheet["feeds"] = parsed(parse_feeds, "GT - Tube Feeding:\n" + other + " - Tube Feeding:")
                self.assertEqual(ids(sheet), {GT})
                self.assertNotEqual(feeding_method("Gastrostomy tube and " + other + " tube"), "GJ")

    def test_known_recorded_method_needs_neither_formula_nor_rate(self):
        for method, expected in (("GT", GT), ("PEG", GT), ("GJ", GJ), ("PEG-J", GJ)):
            with self.subTest(method=method):
                sheet = new_sheet("R9001")
                sheet["feeds"] = parsed(parse_feeds, "Feeding Method: " + method)
                self.assertEqual(sheet["feeds"]["rows"][0]["formula"], "")
                self.assertEqual(sheet["feeds"]["rows"][0]["rate"], "")
                self.assertEqual(ids(sheet), {expected})

    def test_known_enteral_route_needs_neither_formula_nor_rate(self):
        for route, expected in (("Gastrostomy tube", GT), ("Gastrojejunostomy tube", GJ)):
            with self.subTest(route=route):
                sheet = new_sheet("R9001")
                sheet["diet"] = diet_route(route)
                row = sheet["diet"]["enteral"][0]
                self.assertEqual(row["formula"], "")
                self.assertEqual(row["rate"], "")
                self.assertEqual(ids(sheet), {expected})

    def test_unknown_method_does_not_fall_back_to_a_source_label(self):
        sheet = new_sheet("R9001")
        sheet["feeds"] = parsed(parse_feeds, "Gastrostomy - Tube Feeding:")
        sheet["feeds"]["rows"][0]["method"] = "UNK"
        sheet["diet"] = diet_route("Gastrostomy tube")
        sheet["diet"]["enteral"][0]["method"] = "UNK"
        self.assertEqual(ids(sheet), set())
        sheet["devices"] = parsed(parse_devices, "Gastrostomy/Enterostomy 14 Fr")
        self.assertEqual(ids(sheet), set())

    def test_manual_method_cannot_override_a_contradictory_named_route(self):
        for label in ("Nasogastric", "Nasojejunal", "Orogastric", "Jejunostomy"):
            for method in ("GT", "GJ"):
                with self.subTest(label=label, method=method):
                    sheet = new_sheet("R9001")
                    sheet["feeds"] = parsed(parse_feeds, label + " - Tube Feeding:")
                    sheet["feeds"]["rows"][0]["method"] = method
                    self.assertEqual(ids(sheet), set())
                    sheet["feeds"] = None
                    sheet["diet"] = diet_route(label)
                    sheet["diet"]["enteral"][0]["method"] = method
                    self.assertEqual(ids(sheet), set())
        sheet = new_sheet("R9001")
        sheet["feeds"] = parsed(parse_feeds, "PEG - Tube Feeding:")
        sheet["feeds"]["rows"][0]["method"] = "GT"
        sheet["diet"] = diet_route("PEG")
        sheet["diet"]["enteral"][0]["method"] = "GT"
        self.assertEqual(ids(sheet), {GT})

    def test_historical_formula_comment_does_not_cancel_current_enteral_route(self):
        sheet = new_sheet("R9001")
        sheet["diet"] = parsed(parse_diet, "Dietary Orders:\nDiet tube feeding\n"
                               "Route: Gastrostomy tube\nComments: Previously used a different formula.")
        self.assertIn("Previously", sheet["diet"]["enteral"][0]["source"])
        self.assertEqual(ids(sheet), {GT})

    def test_removed_excluded_or_future_devices_do_not_supply_status(self):
        sheet = new_sheet("R9001")
        sheet["devices"] = parsed(parse_devices, "[REMOVED] Gastrostomy 14 Fr")
        self.assertEqual(ids(sheet), set())
        for change in ({"include": False}, {"removed": True}, {"date": "12/01/2099"}):
            with self.subTest(change=change):
                sheet["devices"] = parsed(parse_devices, "Gastrostomy 14 Fr")
                sheet["devices"]["rows"][0].update(change)
                self.assertEqual(ids(sheet), set())
        for status in ("Removed", "Discontinued", "Historical", "Not currently present", "Planned", "Held", "No"):
            with self.subTest(status=status):
                sheet["devices"] = parsed(parse_devices, "Gastrostomy 14 Fr - Status: " + status)
                self.assertEqual(ids(sheet), set())
        sheet["devices"] = parsed(parse_devices, "Gastrostomy 14 Fr - Status: Not removed")
        self.assertEqual(ids(sheet), {GT})

    def test_removed_excluded_held_and_future_recorded_feeds_do_not_supply_status(self):
        sheet = new_sheet("R9001")
        for prefix in ("[REMOVED] ", "[Held] ", "[Stopped] ", "[START ON 12/01/2099] "):
            with self.subTest(prefix=prefix):
                sheet["feeds"] = parsed(parse_feeds, prefix + "GT - Tube Feeding:")
                self.assertEqual(ids(sheet), set())
        sheet["feeds"] = parsed(parse_feeds, "Feeding Method: GT")
        sheet["feeds"]["rows"][0]["include"] = False
        self.assertEqual(ids(sheet), set())

    def test_removed_excluded_held_and_future_orders_do_not_supply_status(self):
        sheet = new_sheet("R9001")
        for prefix in ("[REMOVED] ", "[DISCONTINUED] ", "[Held by provider] ", "[START ON 12/01/2099] "):
            with self.subTest(prefix=prefix):
                sheet["diet"] = diet_route("Gastrostomy tube", prefix)
                self.assertEqual(ids(sheet), set())
        sheet["diet"] = diet_route("Gastrostomy tube")
        sheet["diet"]["enteral"][0]["include"] = False
        self.assertEqual(ids(sheet), set())

    def test_failed_source_flags_hide_retained_evidence(self):
        cases = (("u", "devices", "devices_hidden"), ("v", "neuro_devices", "neuro_devices_hidden"),
                 ("t", "feeds", "feeds_hidden"), ("x", "diet", "diet_hidden"), ("ab", "diet", "diet_hidden"))
        for section, field, hidden in cases:
            for action in (hidden, "not_imported", "not_updated"):
                with self.subTest(section=section, action=action):
                    sheet = new_sheet("R9001")
                    if field in ("devices", "neuro_devices"):
                        sheet[field] = parsed(parse_devices, "Gastrostomy 14 Fr", section=section)
                    elif field == "feeds":
                        sheet[field] = parsed(parse_feeds, "Feeding Method: GT")
                    else:
                        sheet[field] = diet_route("Gastrostomy tube")
                    sheet["import_warnings"] = {section: [diagnostic(section, "section_parse_failed", action=action)]}
                    self.assertEqual(ids(sheet), set())

    def test_incomplete_rate_warning_does_not_hide_a_known_route(self):
        sheet = new_sheet("R9001")
        sheet["diet"] = diet_route("Gastrostomy tube")
        sheet["import_warnings"] = {"x": [diagnostic("x", "nutrition_incomplete", action="field_unknown")]}
        self.assertEqual(ids(sheet), {GT})
        sheet["diet"] = None
        sheet["feeds"] = parsed(parse_feeds, "Feeding Method: GJ")
        sheet["import_warnings"] = {"t": [diagnostic("t", "feeds_conflict", field="rate", action="field_unknown")]}
        self.assertEqual(ids(sheet), {GJ})

    def test_new_diet_import_cannot_reuse_an_old_tube_feed_snapshot(self):
        settings = new_vault()["settings"]
        original = import_replacement("R9001", paired("t", "Feeding Method: GT"), settings)
        self.assertFalse(original.errors)
        self.assertEqual(ids(original.sheet), {GT})
        updated = import_sections(original.sheet, paired("ab", "Dietary Orders:\nNPO"), settings)
        self.assertFalse(updated.errors)
        self.assertEqual(updated.sheet["diet"]["recorded_feed_ids"], [])
        self.assertEqual(ids(updated.sheet), set())
        refreshed = import_sections(updated.sheet, paired("t", "Feeding Method: GJ"), settings)
        self.assertFalse(refreshed.errors)
        self.assertEqual(ids(refreshed.sheet), {GJ})

    def test_failed_diet_cannot_reveal_linked_feeds_but_current_device_still_counts(self):
        sheet = new_sheet("R9001")
        sheet["feeds"] = parsed(parse_feeds, "Feeding Method: GT")
        sheet["diet"] = diet_route("Gastrostomy tube")
        sheet["diet"]["recorded_feed_ids"] = [sheet["feeds"]["rows"][0]["id"]]
        sheet["import_warnings"] = {"ab": [diagnostic("ab", "section_parse_failed", action="diet_hidden")]}
        self.assertEqual(ids(sheet), set())
        sheet["devices"] = parsed(parse_devices, "Gastrostomy 14 Fr")
        self.assertEqual(ids(sheet), {GT})

    def test_full_replacement_uses_only_the_current_paste_and_keeps_source_immutable(self):
        source = (paired("u", "Gastrostomy/Enterostomy Gastrostomy-jejunostomy 14 Fr LUQ")
                  + paired("t", "Feeding Method: GJ")
                  + paired("ab", "Dietary Orders:\nInfant tube feeding\nRoute: GJ gastric port"))
        imported = import_replacement("R9001", source, new_vault()["settings"])
        self.assertFalse(imported.errors)
        before = deepcopy(imported.sheet)
        self.assertEqual(ids(imported.sheet), {GJ})
        self.assertEqual(imported.sheet, before)
        validate_sheet(imported.sheet)
        empty = import_replacement("R9001", paired("ab", "Dietary Orders:\nNPO"), new_vault()["settings"])
        self.assertFalse(empty.errors)
        self.assertEqual(ids(empty.sheet), set())

    def test_medication_route_free_text_and_icu_pn_do_not_establish_tube_status(self):
        sheet = new_sheet("R9001")
        table = "Medications:\n" + "\n".join(
            "•\t" + "\t".join(row) for row in (
                ("Synthetic medication", "1 mL", "Gastrostomy", "Daily", "", "", ""),
                ("Pediatric 2-in-1 PN", "20 mL/hr", "Intravenous", "Continuous", "", "", ""),
            ))
        result = parse_medications(table)
        self.assertFalse(result.error)
        sheet["medications"] = result.rows
        sheet["fields"]["FEN / GI"] = "History of GT. Plan GJ placement."
        sheet["diet"] = parsed(parse_diet, "Dietary Orders:\nTPN at 20 mL/hr")
        self.assertEqual(ids(sheet), set())


if __name__ == "__main__":
    unittest.main()
