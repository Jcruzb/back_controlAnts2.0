"""Sin base de datos: python -m unittest household.test_rhythm_rules"""
import unittest
from datetime import date

from household.rhythm_rules import due, every


class RhythmTests(unittest.TestCase):
    weekly = [date(2026, 11, 7), date(2026, 11, 14), date(2026, 11, 21), date(2026, 11, 28)]

    def test_needs_three_purchases(self):
        self.assertIsNone(every(self.weekly[:2]))
        self.assertEqual(every(self.weekly), 7)

    def test_same_day_tickets_count_once(self):
        self.assertIsNone(every([self.weekly[0], self.weekly[0], self.weekly[1]]))

    def test_due_when_the_usual_gap_has_passed(self):
        self.assertIsNone(due(self.weekly, date(2026, 12, 2)))
        self.assertEqual(due(self.weekly, date(2026, 12, 5)), {"every": 7, "since": 7})

    def test_still_have_some_postpones_the_question(self):
        self.assertIsNone(due(self.weekly, date(2026, 12, 6), checked_on=date(2026, 12, 5)))
        self.assertIsNotNone(due(self.weekly, date(2026, 12, 9), checked_on=date(2026, 12, 5)))
