"""Secciones del súper. Sin base de datos: python3 -m unittest household.test_section_rules"""
import unittest

from household.section_rules import SECTIONS, section_for

EXPECTED = {
    "Fruta y verdura": ["Tomates", "Tomate rama", "Plátanos", "Manzana golden", "Brócoli", "Calabacín ecológico",
                        "Cebolla roja", "Ajos", "Patata", "Pepino almería", "Aguacate hass", "Limones", "Lechuga",
                        "Gazpacho"],
    "Panadería": ["Pan", "Pan de leche", "Pan de molde", "Barra de pan", "Picos camperos", "Panettone", "Croissants",
                  "Bollos de hamburguesa"],
    "Carne y pescado": ["Pechuga de pollo", "Filete pechuga pollo", "Chuletas conejo", "Carne picada", "Salmón",
                        "Merluza", "Pollo troceado", "Atún fresco", "Sardinas"],
    "Charcutería y quesos": ["Queso", "Queso rallado", "Cuña semicurado", "Lonchas mozzarella", "Fuet extra",
                             "Jamón serrano", "Chorizo", "Pechuga de pavo", "Philadelphia queso untar", "Panceta",
                             "Salami"],
    "Lácteos y huevos": ["Leche", "Leche semidesnatada sin lactosa", "leche de avena", "Bebida avena barista",
                         "Huevos", "Huevo m", "Yogures", "Yogur liquido piña", "Mantequilla", "Nata para cocinar",
                         "Bebida alpro", "Bebida de soja", "Actimel", "Danone natural"],
    "Despensa": ["Arroz", "Macarrones", "Lentejas", "Aceite de oliva", "Sal", "Azúcar moreno", "Tomate frito",
                 "Atún", "Café", "Té verde", "Colacao", "Galletas", "Copos avena gruesos", "Mermelada de fresa",
                 "Miel flores luna", "Pimienta negra molida", "Anacardo garrapiñado", "Pan rallado",
                 "Patatas fritas", "Chocolate con leche", "Harina", "Sardinas en lata", "Mejillones en escabeche",
                 "Oreo", "Cola Cao", "Nesquik", "Pringles", "Nescafé"],
    "Bebidas": ["Agua", "Zumo de naranja", "Cerveza mahou", "Vino tinto", "Coca cola", "Refresco de limón",
                "Red Bull", "Coca-cola zero 2 L"],
    "Congelados": ["Fresas congeladas", "Pizza", "Helado de vainilla", "Nuggets pollo", "Patatas prefritas",
                   "Croquetas", "Pescado congelado"],
    "Limpieza": ["Papel cocina", "Papel de cocina", "Detergente", "Lejía", "Lavavajillas", "Bayeta microfibra grande",
                 "Servilletas", "Bolsas de basura", "Ambientador frutos silvestres", "Suavizante", "Estropajos",
                 "Sal lavavajillas", "Toallitas limpieza", "KH7", "Fairy"],
    "Higiene": ["Papel higiénico", "Champú", "H&s champú anticaspa", "Gel de ducha", "Pasta de dientes",
                "Desodorante", "Pañuelos", "Jabón manos", "Crema manos", "Compresas"],
    "Bebé": ["Pañales", "Pañal t5 dodot", "Toallitas bebé", "Potitos", "Leche infantil", "Leche de continuación"],
    "Mascotas": ["Comida gato", "Pienso perro", "Arena para gatos"],
    "Otros": ["Mug stoneware", "Mini árbol navideño", "Pilas", "Papel de regalo", ""],
}


class SectionTests(unittest.TestCase):
    def test_sections_are_the_contract_with_the_frontend(self):
        self.assertEqual(SECTIONS, ["Fruta y verdura", "Panadería", "Carne y pescado", "Charcutería y quesos",
                                    "Lácteos y huevos", "Despensa", "Bebidas", "Congelados", "Limpieza", "Higiene",
                                    "Bebé", "Mascotas", "Otros"])
        self.assertEqual(sorted(EXPECTED), sorted(SECTIONS))

    def test_usual_products(self):
        self.assertGreaterEqual(sum(len(names) for names in EXPECTED.values()), 40)
        for section, names in EXPECTED.items():
            for name in names:
                self.assertEqual(section_for(name), section, name)

    def test_case_accents_and_plural_do_not_matter(self):
        self.assertEqual({section_for(name) for name in ("YOGUR", "yogures", "Yogúr")}, {"Lácteos y huevos"})
        self.assertEqual(section_for("LIMÓN"), section_for("limones"))

    def test_always_one_of_the_sections(self):
        for name in ("", "   ", "¿?", "Cosa rara 3000", None, "-", "***", "€", "—", 0, 12.5, [], b"x", {"a": 1}):
            self.assertEqual(section_for(name), "Otros", repr(name))

    def test_canned_and_fresh_fish_are_not_crossed(self):
        for name in ("Sardinas en lata", "Sardinas lata", "Lata de sardinas", "Mejillones en escabeche",
                     "Atún", "Atún en lata", "Atún en aceite"):
            self.assertEqual(section_for(name), "Despensa", name)
        for name in ("Atún fresco", "Atun fresco", "Sardinas", "Sardinas frescas", "Lomo de atún"):
            self.assertEqual(section_for(name), "Carne y pescado", name)

    def test_same_word_different_product(self):
        self.assertEqual(section_for("Cápsulas detergente"), "Limpieza")
        self.assertEqual(section_for("Cápsulas café"), "Despensa")
        self.assertEqual({section_for("Hummus"), section_for("Guacamole")}, {"Despensa"})


if __name__ == "__main__":
    unittest.main()
