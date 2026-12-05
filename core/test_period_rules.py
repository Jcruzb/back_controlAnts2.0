"""Pruebas sin base de datos: python -m unittest core.test_period_rules"""
from datetime import date
from unittest import TestCase

from core.period_rules import CALENDAR, Rules, estimated_start, label_for, opening_label, shift

PAYDAY = Rules(True, 25, (2027, 1))


class PeriodRulesTest(TestCase):
    def test_shift_crosses_years(self):
        self.assertEqual(shift(2026, 12, 1), (2027, 1))
        self.assertEqual(shift(2027, 1, -1), (2026, 12))

    def test_calendar_mode_is_the_natural_month(self):
        self.assertEqual(label_for(CALENDAR, {}, date(2026, 12, 31)), (2026, 12))
        self.assertEqual(label_for(CALENDAR, {}, date(2027, 1, 1)), (2027, 1))
        self.assertIsNone(opening_label(CALENDAR, date(2026, 12, 24)))

    def test_history_before_the_switch_keeps_starting_on_day_one(self):
        self.assertEqual(estimated_start(PAYDAY, 2026, 12), date(2026, 12, 1))
        self.assertEqual(label_for(PAYDAY, {}, date(2026, 11, 26)), (2026, 11))
        self.assertEqual(label_for(PAYDAY, {}, date(2026, 12, 24)), (2026, 12))

    def test_unopened_period_is_estimated_with_the_usual_payday(self):
        self.assertEqual(estimated_start(PAYDAY, 2027, 1), date(2026, 12, 25))
        self.assertEqual(label_for(PAYDAY, {}, date(2026, 12, 25)), (2027, 1))
        self.assertEqual(label_for(PAYDAY, {}, date(2027, 1, 24)), (2027, 1))
        self.assertEqual(label_for(PAYDAY, {}, date(2027, 1, 25)), (2027, 2))

    def test_real_payday_moves_the_boundary_both_ways(self):
        early = {(2027, 1): date(2026, 12, 21)}
        self.assertEqual(label_for(PAYDAY, early, date(2026, 12, 20)), (2026, 12))
        self.assertEqual(label_for(PAYDAY, early, date(2026, 12, 21)), (2027, 1))
        late = {(2027, 2): date(2027, 2, 2)}
        self.assertEqual(label_for(PAYDAY, late, date(2027, 1, 30)), (2027, 1))
        self.assertEqual(label_for(PAYDAY, late, date(2027, 2, 1)), (2027, 1))
        self.assertEqual(label_for(PAYDAY, late, date(2027, 2, 2)), (2027, 2))

    def test_a_payroll_opens_the_nearest_period(self):
        self.assertEqual(opening_label(PAYDAY, date(2026, 12, 24)), (2027, 1))
        self.assertEqual(opening_label(PAYDAY, date(2026, 12, 20)), (2027, 1))
        self.assertEqual(opening_label(PAYDAY, date(2027, 1, 2)), (2027, 1))
        self.assertEqual(opening_label(PAYDAY, date(2027, 1, 26)), (2027, 2))

    def test_usual_day_is_clamped_to_short_months(self):
        rules = Rules(True, 31, (2027, 1))
        self.assertEqual(estimated_start(rules, 2027, 3), date(2027, 2, 28))
