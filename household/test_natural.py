from datetime import datetime
from unittest import TestCase

from .natural import next_occurrence, parse_when

NOW = datetime(2026, 12, 5, 15, 45)  # sábado


class ParseWhenTests(TestCase):
    def check(self, text, expected, rest):
        self.assertEqual(parse_when(text, NOW), (expected, rest))

    def test_day_words_and_clock(self):
        self.check("mañana a las 9 sacar la basura", datetime(2026, 12, 6, 9, 0), "sacar la basura")
        self.check("mañana por la mañana comprar pan", datetime(2026, 12, 6, 9, 0), "comprar pan")
        self.check("sacar la basura el viernes por la tarde", datetime(2026, 12, 11, 17, 0), "sacar la basura")
        self.check("pasado mañana llamar al seguro", datetime(2026, 12, 7, 9, 0), "llamar al seguro")
        self.check("a las 8 y media de la tarde cena", datetime(2026, 12, 5, 20, 30), "cena")

    def test_bare_hour_picks_the_next_sensible_moment(self):
        self.check("a las 6 recoger a la niña", datetime(2026, 12, 5, 18, 0), "recoger a la niña")
        self.check("a las 7 de la mañana correr", datetime(2026, 12, 6, 7, 0), "correr")
        self.check("esta noche sacar el pollo", datetime(2026, 12, 5, 21, 0), "sacar el pollo")

    def test_relative_and_explicit_dates(self):
        self.check("en 2 horas tender la ropa", datetime(2026, 12, 5, 17, 45), "tender la ropa")
        self.check("en media hora apagar el horno", datetime(2026, 12, 5, 16, 15), "apagar el horno")
        self.check("15/01/2027 21:00 Descongelar la cena", datetime(2027, 1, 15, 21, 0), "Descongelar la cena")
        self.check("el 15 de enero a las 21:00 cena", datetime(2027, 1, 15, 21, 0), "cena")
        self.check("el 20 a las 10 pagar el alquiler", datetime(2026, 12, 20, 10, 0), "pagar el alquiler")

    def test_no_date_and_impossible_date(self):
        self.check("comprar pan", None, "comprar pan")
        with self.assertRaises(ValueError):
            parse_when("el 31 de febrero cena", NOW)


class NextOccurrenceTests(TestCase):
    def test_month_end_and_catch_up(self):
        self.assertEqual(next_occurrence(datetime(2026, 1, 31, 9), "monthly"), datetime(2026, 2, 28, 9))
        self.assertEqual(next_occurrence(datetime(2026, 11, 1, 9), "weekly", after=NOW), datetime(2026, 12, 6, 9))
        self.assertIsNone(next_occurrence(NOW, ""))
