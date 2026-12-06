"""Nombres limpios de tiendas y productos, y posibles duplicados. Sin base de datos:
python3 -m unittest household.test_naming_rules"""
import unittest

from household.naming_rules import product_name, same_store, similar_products, similarity, store_name
from household.receipt_parse import normalize, suggested_name


class StoreNameTests(unittest.TestCase):
    def test_company_names_become_the_short_trade_name(self):
        for raw, clean in (("LIDL SUPERMERCADOS S.A.U", "Lidl"),
                           ("CENTROS COMERCIALES CARREFOUR S.A.", "Carrefour"),
                           ("MERCADONA S.A.", "Mercadona"),
                           ("AHORRAMAS, S.A.", "Ahorramas"),
                           ("DIA RETAIL ESPAÑA S.A.U.", "Dia"),
                           ("Supermercados Champion SAU", "Champion"),
                           ("FRUTAS PEPE S.L.", "Frutas Pepe"),
                           ("Supermercados Paco S.L.U.", "Paco"),
                           ("DISTRIBUIDORA DE ALIMENTACION PEREZ S.L.", "Perez"),
                           ("EL CORTE INGLES S.A.", "El Corte Inglés"),
                           ("DISTRIBUIDORA INTERNACIONAL DE ALIMENTACION S.A.", "Dia"),
                           ("dia market", "Dia"),
                           ("LA SIRENA ALIMENTACION CONGELADA S.L.U.", "La Sirena")):
            self.assertEqual(store_name(raw), clean, raw)

    def test_unknown_store_without_company_form_is_kept(self):
        self.assertEqual(store_name("Frutería Paco"), "Frutería Paco")
        self.assertEqual(store_name("Panadería de la Plaza"), "Panadería de la Plaza")
        self.assertEqual(store_name("  bar   la esquina "), "Bar la Esquina")
        self.assertEqual(store_name("El Buen Día"), "El Buen Día")  # «Dia» solo cuenta al principio…
        self.assertEqual(store_name("Día de la Madre Floristería"), "Día de la Madre Floristería")  # …y a solas
        self.assertEqual(store_name("Compra"), "Compra")
        self.assertEqual(store_name("Bolsa"), "Bolsa")

    def test_never_empty_and_stable(self):
        self.assertEqual(store_name("Supermercado S.L."), "Supermercado")
        self.assertEqual(store_name("S.A."), "S.A.")
        for raw in ("LIDL SUPERMERCADOS S.A.U", "FRUTAS PEPE S.L.", "Frutería Paco", "bar la esquina",
                    "EL CORTE INGLES S.A.", "LA SIRENA ALIMENTACION CONGELADA S.L.U."):
            self.assertEqual(store_name(store_name(raw)), store_name(raw))

    def test_old_keys_lead_to_the_same_store(self):
        # Las claves ya guardadas son normalize(tienda cruda): deben reconocerse como la misma tienda.
        for raw in ("LIDL SUPERMERCADOS S.A.U", "FRUTAS PEPE S.L.", "CENTROS COMERCIALES CARREFOUR S.A.",
                    "LA SIRENA ALIMENTACION CONGELADA S.L.U.", "DISTRIBUIDORA INTERNACIONAL DE ALIMENTACION S.A."):
            self.assertEqual(store_name(normalize(raw)), store_name(raw))
            self.assertTrue(same_store(normalize(raw), store_name(raw)))
        self.assertFalse(same_store("Lidl", "Aldi"))


class NeverRaiseTests(unittest.TestCase):
    """Estas reglas leen datos guardados (tiendas, productos) y texto libre: nunca lanzan."""
    BAD = ("", None, "   ", "-", "?", ".", "***", "€", "—", 0, 12.5, [], b"x", {"a": 1})

    def test_store_name(self):
        for value in self.BAD:
            self.assertIsInstance(store_name(value), str, repr(value))
        self.assertEqual([store_name(value) for value in ("", None, "   ", " - ", "***", "€", "—")],
                         ["", "", "", "-", "***", "€", "—"])
        self.assertFalse(same_store("-", "Lidl"))

    def test_product_name_and_similar_products(self):
        for value in self.BAD:
            self.assertIsInstance(product_name(value), str, repr(value))
            self.assertEqual(similar_products(value, [(1, "Leche"), (2, None), (3, "-"), (4, 7)]), [], repr(value))
            self.assertEqual(similarity(value, value), 0, repr(value))
        self.assertEqual([product_name(value) for value in ("", None, "-", "***")], ["", "", "-", "***"])
        self.assertEqual(similar_products("Leche", None), [])
        self.assertEqual(similar_products("Leche", [(1, None), (2, 7), (3, "Leche")]), [{"id": 3, "name": "Leche"}])


class ProductNameTests(unittest.TestCase):
    def test_real_ticket_lines(self):
        for raw, clean in (("SIN LACTOSA SEMIDESN", "Leche semidesnatada sin lactosa"),
                           ("AMBIENT FRUTOS SILVE", "Ambientador frutos silvestres"),
                           ("BEBIDA AVENA BARISTA", "Bebida avena barista"),
                           ("LECHE SEMI SIN 1L", "Leche semidesnatada sin lactosa 1 L"),
                           ("PHILADELPHIA QUE UNT", "Philadelphia queso untar"),
                           ("PERA CONFERE. GRANEL", "Pera conferencia"),
                           ("PIMIENTA NEGRA MOL.", "Pimienta negra molida"),
                           ("MUESLI CRU FRUTA SEC", "Muesli crujiente fruta seca"),
                           ("BAYETA MICROF GRANDE", "Bayeta microfibra grande"),
                           ("PEPINO ALMERÍA UD.", "Pepino almería"),
                           ("PAN DE MOLDE 820G", "Pan de molde"),
                           ("PANETTONE CRF 500G", "Panettone"),
                           ("AJOS CDC 250G", "Ajos"),
                           ("HUEVO M 12H", "Huevo m"),
                           ("SERVILLETAS 200UDS", "Servilletas"),
                           ("SERVILLETAS 1 CAPA", "Servilletas 1 capa"),
                           ("LECHE SEMI HACDO 6X1L", "Leche semidesnatada 6x1 L"),
                           ("RONDITAS ZERO 186G 2K43", "Ronditas zero"),
                           ("CUÑA SEMICURADO", "Cuña semicurado")):
            self.assertEqual(product_name(raw), clean, raw)

    def test_abbreviations(self):
        for raw, clean in (("LECHE DESNAT S/LACT 1L", "Leche desnatada sin lactosa 1 L"),
                           ("YOG NAT 4X125G", "Yogur natural"),
                           ("YOG DESNAT", "Yogur desnatado"),
                           ("PAN INT C/SEMILLAS", "Pan integral con semillas"),
                           ("TOM TRITUR 400G", "Tomate triturado"),
                           ("ZANAH. BOLSA 1KG", "Zanahoria bolsa 1 kg"),
                           ("QUES RALL 200 G", "Queso rallado"),
                           ("QUESO SEMI", "Queso semicurado"),
                           ("GALL S/G", "Galletas sin gluten"),
                           ("PAST. DENT.", "Pasta dental"),
                           ("CHOC NEGRO 70%", "Chocolate negro 70%")):
            self.assertEqual(product_name(raw), clean, raw)

    def test_sizes_that_tell_products_apart_are_kept_at_the_end(self):
        # Litros, cl, ml y kilos distinguen formatos (lata de 33 cl y botella de 2 L): se conservan.
        # Gramos y recuentos («820G», «12H», «200UDS») son ruido de ticket y se quitan.
        for raw, clean in (("COCA-COLA ZERO 2L", "Coca-cola zero 2 L"),
                           ("COCA COLA ZERO 33CL", "Coca cola zero 33 cl"),
                           ("ACEITE GIRASOL 5 L", "Aceite girasol 5 L"),
                           ("AGUA 1,5L", "Agua 1,5 L"),
                           ("ARROZ SOS 1KG", "Arroz sos 1 kg"),
                           ("MUG STONEWARE 390ML", "Mug stoneware 390 ml"),
                           ("YOG NAT 4X125G", "Yogur natural"),
                           ("CERVEZA MAHOU 6U", "Cerveza mahou")):
            self.assertEqual(product_name(raw), clean, raw)
        self.assertNotEqual(product_name("COCA-COLA ZERO 2L"), product_name("COCA-COLA ZERO 33CL"))
        # Otro tamaño del mismo producto sale como posible duplicado, no como el mismo.
        self.assertEqual(similar_products("Coca-cola zero 2 L", [(1, "Coca-cola zero 33 cl")]),
                         [{"id": 1, "name": "Coca-cola zero 33 cl"}])

    def test_never_empty(self):
        self.assertEqual(product_name("1234"), "1234")
        self.assertEqual(product_name("500G"), "500g")
        self.assertEqual(product_name("  COLACAO  "), "Colacao")
        self.assertEqual(product_name("x" * 300), "X" + "x" * 99)
        self.assertEqual(suggested_name("PAN DE LECHE 320G"), "Pan de leche")


class SimilarTests(unittest.TestCase):
    PRODUCTS = [(1, "leche de avena", 0), (2, "Papel higiénico", 1), (3, "Leche", 2), (4, "Pan", 0),
                (5, "Tomates", 0), (6, "Yogures naturales", 0), (7, "Pan de molde 820g", 0)]

    def names(self, name):
        return [row["name"] for row in similar_products(name, self.PRODUCTS)]

    def test_oat_drink_is_probably_the_oat_milk(self):
        self.assertEqual(similar_products("Bebida avena barista", self.PRODUCTS), [{"id": 1, "name": "leche de avena"}])

    def test_one_common_word_with_different_surnames_is_not_enough(self):
        # «Papel cocina» y «Papel higiénico» comparten solo «papel» y cada uno tiene su apellido:
        # son productos distintos. Proponerlos como duplicado sería ruido en cada ticket.
        self.assertEqual(self.names("Papel cocina"), [])
        self.assertEqual(self.names("Bolitas choco leche"), [])
        self.assertNotIn("Leche", self.names("Pan de leche"))
        # El sinónimo solo cuenta si coincide otra palabra: «Bebida de soja» no es «Leche».
        self.assertEqual(self.names("Bebida de soja"), [])

    def test_plural_accents_and_generic_name(self):
        self.assertEqual(self.names("Tomate rama"), ["Tomates"])
        self.assertEqual(self.names("Yogur natural"), ["Yogures naturales"])
        self.assertEqual(self.names("Leche semidesnatada sin lactosa"), ["Leche"])
        self.assertEqual(self.names("Pan de molde"), ["Pan de molde 820g", "Pan"])

    def test_at_most_three_and_best_first(self):
        many = [(index, name) for index, name in enumerate(
            ["Yogur", "Yogur natural", "Yogur natural azucarado", "Yogur griego natural", "Queso"])]
        found = similar_products("Yogur natural", many)
        self.assertEqual(len(found), 3)
        self.assertEqual(found[0], {"id": 1, "name": "Yogur natural"})
        self.assertEqual(similarity("Queso", "Yogur"), 0)
        self.assertEqual(similar_products("Mug stoneware", []), [])


if __name__ == "__main__":
    unittest.main()
