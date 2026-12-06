"""Sin base de datos: python -m unittest household.test_pace_rules"""
import unittest
from decimal import Decimal as D

from household.pace_rules import pace, text


class PaceTests(unittest.TestCase):
    usual = [D("500"), D("520"), D("510")]  # media 510

    def test_warns_when_clearly_above_the_usual(self):
        found = pace(12, D("640"), self.usual)
        self.assertEqual(found, {"spent": D("640"), "usual": D("510"), "gap": D("130"), "percent": 25})
        self.assertEqual(text(12, found), "Vais un 25 % más rápido de lo habitual: 640 € en gastos del día a día "
                         "en los primeros 12 días del periodo; lo normal a estas alturas son unos 510 €.")

    def test_needs_two_previous_periods_with_data(self):
        self.assertIsNone(pace(12, D("640"), []))
        self.assertIsNone(pace(12, D("640"), [D("300")]))
        self.assertIsNone(pace(12, D("640"), [D("300"), None, None]))
        self.assertIsNotNone(pace(12, D("640"), [D("300"), None, D("300")]))

    def test_periods_with_nothing_spent_by_that_day_are_left_out(self):
        self.assertIsNone(pace(5, D("50"), [D("0"), D("0")]))
        self.assertIsNone(pace(12, D("640"), [D("0"), D("600")]))
        self.assertIsNone(pace(12, D("640"), [0, None, D("600")]))
        # Un mes en que se empezó a apuntar tarde no baja la media: 285, no 190.
        self.assertIsNone(pace(12, D("300"), [D("0"), D("280"), D("290")]))
        self.assertEqual(pace(12, D("400"), [D("0"), D("280"), D("290")])["usual"], D("285"))

    def test_not_before_day_five(self):
        self.assertIsNone(pace(4, D("640"), self.usual))
        self.assertIsNotNone(pace(5, D("640"), self.usual))

    def test_twenty_percent_is_the_edge(self):
        self.assertIsNone(pace(12, D("611.99"), self.usual))
        self.assertEqual(pace(12, D("612"), self.usual)["percent"], 20)

    def test_fifty_euros_is_the_edge(self):
        low = [D("100"), D("100")]  # +49,99 € es un 50 % más, pero poco dinero
        self.assertIsNone(pace(12, D("149.99"), low))
        self.assertIsNotNone(pace(12, D("150"), low))

    def test_both_conditions_are_required(self):
        self.assertIsNone(pace(12, D("1100"), [D("1000"), D("1000")]))  # +100 €, solo un 10 %

    def test_spending_less_never_warns(self):
        self.assertIsNone(pace(12, D("300"), self.usual))
        self.assertIsNone(pace(12, D("0"), [D("0"), D("0")]))

    def test_amounts_stay_decimal_and_text_rounds_to_whole_euros(self):
        found = pace(9, D("200.50"), [D("100.10"), D("100.25"), D("100.25")])
        self.assertIsInstance(found["usual"], D)
        self.assertEqual(found["percent"], 100)
        self.assertIn("201 € en gastos", text(9, found))
        self.assertIn("unos 100 €.", text(9, found))
