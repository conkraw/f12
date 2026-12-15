"""Synthetic EVD order, device and export regression checks."""
from io import BytesIO
import unittest

from pypdf import PdfReader

from active_orders import parse_active_orders, validate_active_orders
from devices import evd_text
from exports import handoff_html, handoff_pdf, handoff_text
from importing import import_replacement, import_sections
from models import new_vault, save_sheet_in, validate_sheet


TITLE = "Drain/Tube Care- Neuro; External Ventricular Drain; Cont. drain with intermittent monitor; "
DRAIN = "Intracranial Pressure/Ventriculostomy Ventricular drainage catheter Right-Drain Status: Open"


def order(level="10", extra=""):
    return ("\t" + TITLE + level + "\n\t\tFrequency: Until discontinued\n"
            "\t\tNumber of Occurrences: Until Specified\n" + extra)


def section(key, text):
    return key * 10 + "\n" + text + "\n" + key * 10 + "\n"


def sheet(orders, device=DRAIN):
    text = section("v", "Intracranial Pressure Monitor:\n" + device)
    text += section("ah", "Active Orders\nNursing\n" + orders)
    result = import_replacement("P4102", text, new_vault()["settings"])
    if result.errors:
        raise AssertionError(result.errors)
    return result.sheet


class EVDSettingTests(unittest.TestCase):
    def test_open_drain_setting_survives_save_and_exports(self):
        current = sheet(order(extra="\t\tOrder Comments: Alert if ICP >22 or output exceeds 35 mL.\n"))
        saved = save_sheet_in(new_vault(), current)["rooms"]["P4102"]
        validate_sheet(saved)
        self.assertEqual(saved["active_orders"]["evd_setting"], "10")
        self.assertNotIn("Alert", str(saved))
        self.assertEqual(evd_text(saved), "EVD: Open | Ordered setting: 10")
        pdf_text = " ".join(page.extract_text() for page in PdfReader(BytesIO(handoff_pdf(saved))).pages)
        for output in (handoff_text(saved), handoff_html(saved), pdf_text):
            self.assertEqual(output.count("Ordered setting: 10"), 1)
            self.assertNotIn("Alert if ICP", output)

    def test_preserve_explicit_units_and_zero(self):
        for value in ("0", "12.5 cm H2O", "-5", "8 mmHg"):
            with self.subTest(value=value):
                self.assertEqual(evd_text(sheet(order(value) * 2)), "EVD: Open | Ordered setting: " + value)

    def test_order_only_is_labeled_and_negative_inventory_blocks_it(self):
        report = section("ah", "Active Orders\nNursing\n" + order())
        for devices, expected in (
            ("", "EVD order: 10"),
            (section("v", "No EVD"), ""),
            (section("u", "[REMOVED] " + DRAIN), ""),
            (section("u", "No EVD"), ""),
            (section("u", DRAIN.replace("Open", "Clamped")), ""),
            (section("v", DRAIN.replace("Open", "")), "EVD: UNK | Ordered setting: 10"),
            (section("v", DRAIN + "\n" + DRAIN.replace("Open", "Clamped")), "EVD: UNK"),
        ):
            with self.subTest(devices=devices):
                result = import_replacement("P4102", devices + report, new_vault()["settings"])
                self.assertFalse(result.errors)
                self.assertEqual(evd_text(result.sheet), expected)

    def test_ambiguous_or_inactive_order_does_not_supply_a_setting(self):
        for orders in (
            order() + order("12"),
            order() + order(""),
            order("10; 22"),
            order("10 mL/hr"),
            order("ICP > 22"),
            order("", "\t\tOrder Comments: Open at 10\n"),
            order(extra="\t\tOrder Status: Discontinued\n"),
            order(extra="\t\tStatus: Held\n"),
            order().replace("Until discontinued", "On hold"),
            order().replace("Cont. drain with intermittent monitor", "Clamped"),
            order().replace("External Ventricular Drain", "Lumbar Drain"),
            order().replace("Neuro", "GI"),
            "\t" + TITLE + "10\n",
            "\tOther nursing order\n\t\tOrder Comments: " + TITLE + "10\n",
        ):
            with self.subTest(orders=orders):
                self.assertEqual(evd_text(sheet(orders)), "EVD: Open")

    def test_no_assignment_to_multiple_missing_or_closed_drains(self):
        for device in ("", "[REMOVED] " + DRAIN, "ICP monitor-Status: Monitoring",
                       DRAIN.replace("Open", "Clamped"), DRAIN.replace("Open", "Closed"),
                       DRAIN.replace("Open", "Open at 6 cm H2O"), DRAIN + "\n" + DRAIN.replace("Right", "Left")):
            with self.subTest(device=device):
                self.assertNotIn("Ordered setting", evd_text(sheet(order(), device)))
        current = sheet(order(), DRAIN + "\n" + DRAIN.replace("Right", "Left"))
        current["neuro_devices"]["rows"][0]["include"] = False
        self.assertEqual(evd_text(current), "EVD: Open")

    def test_invalid_saved_value_and_non_nursing_category(self):
        data = parse_active_orders("Active Orders\nMedications\n" + order()).data
        self.assertNotIn("evd_setting", data)
        for bad in (True, 10, "10 (estimate)", "10\n20", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_active_orders(dict(data, evd_setting=bad))

    def test_warning_or_new_snapshot_never_reuses_previous_setting(self):
        original = sheet(order())
        self.assertEqual(evd_text(dict(original, import_warnings={"ah": []})), "EVD: Open")
        for text in (section("v", DRAIN), section("ah", "Active Orders\nNone"),
                     section("ah", "Active Orders\nNursing\n" + order("9")), section("ah", "Invalid header")):
            with self.subTest(text=text):
                updated = import_sections(original, text, new_vault()["settings"])
                self.assertNotIn("setting: 10", evd_text(updated.sheet))
        self.assertIn("setting: 10", evd_text(original))
