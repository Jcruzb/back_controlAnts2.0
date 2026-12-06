"""Lectura de tickets sin IA. No necesita base de datos: python -m unittest household.test_receipt_parse"""
import unittest
from datetime import date
from pathlib import Path

from household.receipt_parse import close_alias, from_ai, guess_product, normalize, parse, suggested_name

FIXTURES = Path(__file__).parent / "fixtures_receipts"
TODAY = date(2026, 12, 5)


def ticket(name):
    return parse((FIXTURES / name).read_text(encoding="utf-8"), TODAY)


class ParseTests(unittest.TestCase):
    def test_carrefour_pdf_with_units_promotions_and_coupon(self):
        found = ticket("carrefour_a.txt")
        self.assertEqual((found["store"], found["date"], found["total"], found["adjust"], found["ok"]),
                         ("Carrefour", "2026-11-24", 10733, -500, True))
        lines = {line["text"]: line for line in found["lines"]}
        self.assertEqual((lines["LECHE SEMI SIN 1L"]["quantity"], lines["LECHE SEMI SIN 1L"]["amount"]), (6, 564))
        # 3x2: tres unidades y el descuento restado de la misma línea; sin el código de promoción.
        self.assertEqual((lines["VIVESOY BARISTA 1L"]["quantity"], lines["VIVESOY BARISTA 1L"]["amount"]), (3, 470))
        self.assertIn("RONDITAS ZERO 186G", lines)
        self.assertIn("ANACARDOS TEX-MEX", lines)

    def test_carrefour_pdf_with_several_vouchers(self):
        found = ticket("carrefour_b.txt")
        self.assertEqual((found["total"], found["adjust"], found["ok"], len(found["lines"])), (7622, -2109, True, 16))

    def test_weight_lines_keep_kilos_and_price_per_kilo(self):
        weighed = [line for line in ticket("lidl.txt")["lines"] if "kg" in line]
        self.assertEqual(len(weighed), 3)
        self.assertEqual((weighed[0]["kg"], weighed[0]["per_kg"]), (0.478, 199))

    def test_lidl_with_weights_discounts_and_units(self):
        found = ticket("lidl.txt")
        self.assertEqual((found["store"], found["date"], found["total"], found["ok"]), ("Lidl", "2026-12-05", 7744, True))
        lines = {line["text"]: line for line in found["lines"]}
        self.assertEqual(lines["TOMATE RAMA"]["amount"], 62)
        self.assertEqual((lines["SOBRES PERFUMADOS AR"]["quantity"], lines["SOBRES PERFUMADOS AR"]["amount"]), (3, 297))
        self.assertEqual(sum(1 for line in found["lines"] if line["text"] == "YOGUR FRUTAS TR 500G"), 2)

    def test_misread_ocr_fails_the_checksum(self):
        found = ticket("lidl_ocr.txt")
        self.assertFalse(found["ok"])
        self.assertTrue(found["lines"])

    def test_nothing_readable(self):
        self.assertFalse(parse("hola\nesto no es un ticket", TODAY)["ok"])
        self.assertEqual(parse("", TODAY)["lines"], [])


class MatchTests(unittest.TestCase):
    PRODUCTS = [(1, "Leche", 2), (2, "Pan de molde", 0), (3, "Yogures", 0), (4, "Pan", 1)]

    def test_guess_needs_the_same_first_word(self):
        self.assertEqual(guess_product("LECHE SEMI SIN 1L", self.PRODUCTS), 1)
        self.assertEqual(guess_product("PAN DE MOLDE 820G", self.PRODUCTS), 2)
        self.assertEqual(guess_product("YOGUR FRUTAS TR 500G", self.PRODUCTS), 3)
        self.assertIsNone(guess_product("BOLITAS CHOCO LECHE", self.PRODUCTS))
        self.assertIsNone(guess_product("SIN LACTOSA SEMIDESN", self.PRODUCTS))

    def test_alias_survives_one_misread_letter(self):
        known = {normalize("LECHE SEMI HACDO 6X1L"): 1}
        self.assertEqual(close_alias(normalize("LECHE SEM1 HACDO 6X1L"), known), normalize("LECHE SEMI HACDO 6X1L"))
        self.assertIsNone(close_alias(normalize("LECHE ENTERA HACDO"), known))

    def test_names(self):
        self.assertEqual(normalize("  CALABACÍN  Ecológico. "), "calabacin ecologico")
        self.assertEqual(suggested_name("PAN DE LECHE 320G"), "Pan de leche")
        self.assertEqual(suggested_name("SIN LACTOSA SEMIDESN"), "Leche semidesnatada sin lactosa")


class AiAnswerTests(unittest.TestCase):
    def test_valid_answer_is_checked_against_the_total(self):
        found = from_ai({"s": "Lidl", "d": "2026-12-05", "t": 3.5, "a": -0.5,
                         "l": [["LECHE", 2, "1,80"], ["PAN", 1, 2.2]]}, TODAY)
        self.assertEqual((found["ok"], found["total"], found["date"], found["lines"][0]["amount"]),
                         (True, 350, "2026-12-05", 180))
        self.assertFalse(from_ai({"s": "Lidl", "t": 9, "l": [["LECHE", 1, 1]]}, TODAY)["ok"])

    def test_broken_answer(self):
        self.assertIsNone(from_ai({"l": [["LECHE"]]}, TODAY))
        self.assertIsNone(from_ai({"t": "x", "l": []}, TODAY))


if __name__ == "__main__":
    unittest.main()
