"""Regression checks for section C when the unit is already in the label."""
import unittest

from importing import import_replacement
from lab_windows import nitric_oxide_summary
from models import new_vault
from nitric_oxide import parse_nitric_oxide


GAS = ("Invasive Ventilation:\nSupplemental Gases:\nSupplemental Gases\n"
       "Supplemental Gases: Nitric Oxide\nFiO2 set (%): 30 %\n")
SET = "Parts Per Million Nitric Oxide Set: "
OBSERVED = ("Parts Per Million Nitric Oxide Observed: 8\n"
            "Parts Per Million Nitrogen Dioxide Observed: 0\n"
            "FiO2 (%): 30 %")


class EpicNitricOxideTests(unittest.TestCase):
    def test_supplemental_gas_import_uses_set_even_if_observed_differs(self):
        raw = "cccccccc\n" + GAS + SET + "5\n" + OBSERVED + "\ncccccccc"
        result = import_replacement("P4102", raw.replace("\n","\r\n"), new_vault()["settings"])
        self.assertFalse(result.errors)
        self.assertEqual(result.sheet.get("nitric_oxide_ppm"), "5")
        self.assertIn("NO @ 5 ppm\nMethemoglobin:", nitric_oxide_summary(result.sheet))

    def test_set_alone_identifies_the_unit(self):
        for raw, expected in (("5", "5"), ("2.5", "2.5"), ("0", None),
                              ("5 ppm", "5"), ("5ppm", "5"), ("(S) 5", "5"),
                              ("5 %", ""), ("5 mg", ""), ("5 to 7", ""), ("-5", "")):
            with self.subTest(raw=raw):
                self.assertEqual(parse_nitric_oxide(GAS + SET + raw), expected)

    def test_missing_setting_cannot_be_replaced_by_an_observation(self):
        self.assertEqual(parse_nitric_oxide(GAS + OBSERVED), "")
        self.assertEqual(parse_nitric_oxide(GAS + SET + "\n" + OBSERVED), "")
        self.assertIsNone(parse_nitric_oxide(SET + "5\n" + OBSERVED))
        self.assertEqual(parse_nitric_oxide(GAS + "Nitric oxide PPM (parts per million): 5"), "")

    def test_conflicting_numeric_setpoints_are_not_guessed(self):
        self.assertEqual(parse_nitric_oxide(GAS + SET + "5\n" + SET + "6 ppm"), "")
        self.assertEqual(parse_nitric_oxide(GAS + SET + "5\n" + SET + "5 ppm"), "5")
