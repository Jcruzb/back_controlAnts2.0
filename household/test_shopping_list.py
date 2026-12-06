"""Lista de la compra. Las reglas puras (SplitItemsTests, ListCommandTests) corren sin Django:
python3 -m unittest household.test_shopping_list"""
import io
import json
import unittest
from unittest.mock import MagicMock, Mock, patch

from .shopping_list import list_command, only_items, split_items

try:
    import django  # noqa: F401
except ImportError:  # sin Django solo se ejecutan las reglas puras
    TestCase = object

    def override_settings(**_):
        return lambda test: test
else:
    from django.contrib.auth.models import User
    from django.test import TestCase, override_settings

    from .models import Product, TelegramAccount
    from .telegram import handle_update
    from .telegram_menu import PROMPTS
    from .voice import transcribe


class ListCommandTests(unittest.TestCase):
    def test_the_command_phrase_is_never_the_product(self):
        for text, items in (("Agrega a la lista de compra Papel cocina", "Papel cocina"),
                            ("añade a la lista de la compra leche y 2 pan", "leche y 2 pan"),
                            ("pon en la lista huevos", "huevos"),
                            ("apunta en la lista de la compra tomate", "tomate"),
                            ("necesitamos pan", "pan"),
                            ("falta leche", "leche"),
                            ("compra leche", "leche"),
                            ("nos falta la leche", "leche"),
                            ("hay que comprar pan y huevos, por favor", "pan y huevos"),
                            ("Por favor añade leche a la lista del súper", "leche"),
                            ("pon huevos en la lista de la compra", "huevos"),
                            ("A la lista: pan, leche", "pan, leche"),
                            ("apúntame 3 yogures", "3 yogures"),
                            ("Hay que comprar pan mañana", "pan"),
                            ("compra pan el viernes", "pan"),
                            ("falta azucar", "azucar"),
                            ("necesitamos 2 pan y nata para montar", "2 pan y nata para montar"),
                            ("añádeme pan", "pan")):
            self.assertEqual(list_command(text), ("add", items), text)
        self.assertEqual(split_items(list_command("añade a la lista de la compra leche y 2 pan")[1]),
                         [(None, "leche"), (2, "pan")])
        self.assertEqual(split_items(list_command("Agrega a la lista de compra Papel cocina")[1]),
                         [(None, "Papel cocina")])

    def test_previous_orders_still_work(self):
        self.assertEqual(list_command("Apunta leche"), ("add", "leche"))
        self.assertEqual(list_command("Apunta 2 leche"), ("add", "2 leche"))
        self.assertEqual(list_command("Apunta: leche, 2 pan y huevos."), ("add", "leche, 2 pan y huevos"))
        self.assertEqual(list_command("Quita leche de la lista"), ("remove", "leche"))
        self.assertEqual(list_command("Quita leche"), ("remove", "leche"))
        self.assertEqual(list_command("tacha pan y huevos de la lista de la compra"), ("remove", "pan y huevos"))
        self.assertEqual(list_command("borra de la lista pan"), ("remove", "pan"))

    def test_repeated_order_from_a_field_that_already_says_apunta(self):
        # La web («Añadir a la lista») y Telegram («Añadir producto») anteponen «Apunta» a lo escrito.
        self.assertEqual(list_command("Apunta Agrega a la lista de compra Papel cocina"), ("add", "Papel cocina"))
        self.assertEqual(list_command("Apunta necesitamos pan"), ("add", "pan"))
        self.assertEqual(list_command("Apunta leche a la lista"), ("add", "leche"))
        self.assertEqual(only_items("en la lista de la compra tomate"), "tomate")
        self.assertEqual(only_items("leche, 2 pan y huevos"), "leche, 2 pan y huevos")
        # Un producto que de verdad se llama así no se recorta.
        self.assertEqual(list_command("Apunta compra semanal", ["Compra semanal"]), ("add", "compra semanal"))

    def test_words_with_accent_are_products_not_infinitives(self):
        # Las notas de voz transcriben siempre con tilde.
        for word in ("azúcar", "kéfir", "néctar", "almíbar", "tóner", "váter", "táper", "cáncer"):
            self.assertEqual(list_command("Falta " + word), ("add", word), word)
        for word in ("azucar", "calamar", "caviar", "kefir", "cheddar", "nectar", "almibar", "vater", "taper",
                     "tupper", "toner", "ginger", "eyeliner", "collar", "alfiler", "hogar", "cracker", "burger",
                     "lager"):
            self.assertEqual(list_command("Necesitamos " + word), ("add", word), word)
        for text, items in (("Compra azúcar moreno", "azúcar moreno"), ("Necesitamos kéfir", "kéfir"),
                            ("Compra néctar de melocotón", "néctar de melocotón"), ("Falta almíbar", "almíbar"),
                            ("Necesito tóner", "tóner"), ("Falta leche y azúcar", "leche y azúcar"),
                            ("Compra pan, azúcar y huevos", "pan, azúcar y huevos"),
                            ("Apunta falta azúcar", "azúcar")):
            self.assertEqual(list_command(text), ("add", items), text)
        for text in ("Necesito freír", "Necesitamos reír", "Falta pagar", "Necesitamos hablar"):
            self.assertIsNone(list_command(text), text)

    def test_a_number_at_the_end_is_part_of_the_name(self):
        # Igual que siempre: solo la cantidad inicial es cantidad. «Talla 4» o «2 en 1» son nombre.
        for name in ("pañales talla 4", "dodot talla 5", "leche de continuación 2", "champú 2 en 1", "Fairy 3 en 1",
                     "protector solar 50", "Gillette Mach 3", "WD 40", "pilas AAA 4", "papel higiénico 12",
                     "Coca cola zero 2", "Aquarius 2", "7up", "Kas 2 L", "leche 0", "yogur 0%", "leche 2",
                     "leche x2", "leche x 2"):
            self.assertEqual(split_items(name), [(None, name)], name)
            self.assertEqual(list_command("Apunta " + name), ("add", name), name)
        self.assertEqual(split_items(list_command("Añade leche 2")[1]), [(None, "leche 2")])
        self.assertEqual(split_items("2 pañales talla 4"), [(2, "pañales talla 4")])

    def test_notes_with_a_date_are_not_products(self):
        self.assertIsNone(list_command("Anota: cita médico el lunes"))
        self.assertIsNone(list_command("Apunta: reunión mañana a las 9"))
        self.assertEqual(list_command("Apunta: leche, 2 pan y huevos"), ("add", "leche, 2 pan y huevos"))

    def test_never_raises(self):
        for value in ("", None, "   ", "-", "?", ".", "***", "€", "—", 0, 12.5, [], b"x", {"a": 1}):
            self.assertIsNone(list_command(value), repr(value))

    def test_other_messages_are_not_list_orders(self):
        for text in ("Lista", "Compré leche y 2 pan", "Compre leche", "He comprado pan", "Tarea comprar leche",
                     "Recuérdame mañana comprar pan", "pon la lavadora", "Añadir gasto", "Añadir producto",
                     "Compra y despensa", "Compra 12,50", "Mercadona 12,50", "Hecha 12", "Confirmar compra 3",
                     "Apunta", "Ver serie Severance"):
            self.assertIsNone(list_command(text), text)

    def test_a_text_that_ends_in_an_amount_is_an_expense_never_a_list(self):
        for text in ("Anota taxi 12,30", "Añade gasolina 45,00", "Agrega cena 32,50 €", "Necesito gasolina 20,00",
                     "Falta pagar luz 30,50", "Pon gasolina 40,00", "Faltan 12,50", "Compra Mercadona 23,40",
                     "Compra leche 2,50", "Apunta leche 3 €", "Apunta Compra leche 2,50"):
            self.assertIsNone(list_command(text), text)

    def test_an_order_without_a_product_never_stores_the_phrase(self):
        # Orden de lista reconocida pero sin producto: ("add", "") → «Dime qué quieres apuntar».
        for text in ("Agrega a la lista de compra", "añade a la lista de la compra", "Añade a la lista",
                     "Apunta agrega a la lista de compra", "Apunta a la lista", "apunta 12", "Apunta de la compra"):
            self.assertEqual(list_command(text), ("add", ""), text)
            self.assertEqual(split_items(list_command(text)[1]), [])
        self.assertIsNone(list_command("compra de la semana"))
        self.assertIsNone(list_command("Quita de la lista"))

    def test_need_verbs_only_add_what_looks_like_products(self):
        for text in ("falta pagar 30 luz", "Necesito ayuda", "Necesitamos hablar", "Falta mucho para el viernes?",
                     "Falta poco", "compra hecha", "necesito ir al médico", "falta mañana",
                     "falta una cosa muy rara de la tienda", "necesitamos leche 2 veces", "¿Falta leche?",
                     "Anota que mañana viene el fontanero", "Apunta que hay que llamar", "Añade tarea comprar regalo",
                     "Añade una tarea"):
            self.assertIsNone(list_command(text), text)
        # El cuándo no es parte del nombre: «pan», nunca «Pan mañana».
        self.assertEqual(list_command("Hay que comprar pan mañana"), ("add", "pan"))
        self.assertEqual(list_command("necesitamos huevos y leche esta tarde"), ("add", "huevos y leche"))


class SplitItemsTests(unittest.TestCase):
    def test_lists_with_and_without_quantities(self):
        self.assertEqual(split_items("Leche, 2 pan y huevos."), [(None, "Leche"), (2, "pan"), (None, "huevos")])
        self.assertEqual(split_items("dos de leche y una barra de pan"), [(2, "leche"), (1, "barra de pan")])
        self.assertEqual(split_items("tomates\nqueso; 3 yogures"), [(None, "tomates"), (None, "queso"), (3, "yogures")])

    def test_known_name_with_conjunction_is_not_split(self):
        self.assertEqual(split_items("sal y pimienta, aceite", ["Sal y pimienta"]),
                         [(None, "sal y pimienta"), (None, "aceite")])


class AddToListTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("list-user")
        self.family = user.profile.family
        self.account = TelegramAccount.objects.create(user=user, family=self.family, chat_id=51)
        Product.objects.create(family=self.family, name="Leche", wanted=3)
        self.sequence = 0

    def send(self, text=None, parent=None, voice=None, bot=None):
        self.sequence += 1
        message = {"chat": {"type": "private", "id": 51}, "from": {"id": 51}}
        if text is not None:
            message["text"] = text
        if voice:
            message["voice"] = voice
        if parent:
            message["reply_to_message"] = {"text": parent, "from": {"is_bot": True}}
        return handle_update({"update_id": self.sequence, "message": message}, bot=bot)

    def wanted(self, name):
        return Product.objects.get(family=self.family, name__iexact=name).wanted

    def test_several_products_without_quantity(self):
        reply = self.send("Apunta leche, 2 pan y huevos")[1]
        self.assertIn("Pan · 2", reply)
        self.assertEqual((self.wanted("leche"), self.wanted("pan"), self.wanted("huevos")), (3, 2, 1))

    def test_bare_name_never_inflates_and_quantity_still_adds(self):
        self.send("Apunta leche")
        self.assertEqual(self.wanted("leche"), 3)
        self.send("Apunta 2 leche")
        self.assertEqual(self.wanted("leche"), 5)

    def test_guided_prompt_accepts_a_list(self):
        self.send("leche y pan", parent=PROMPTS["Añadir producto"][0])
        self.assertEqual(self.wanted("pan"), 1)

    def test_everyday_phrases_never_store_the_phrase(self):
        self.send("Agrega a la lista de compra Papel cocina")
        self.send("añade a la lista de la compra leche y 2 pan")
        self.send("necesitamos huevos")
        # Respuesta a «Añadir producto»: el bot antepone «Apunta» a la frase entera.
        self.send("pon en la lista tomate", parent=PROMPTS["Añadir producto"][0])
        self.assertEqual(sorted(Product.objects.filter(family=self.family).values_list("name", flat=True)),
                         ["Huevos", "Leche", "Pan", "Papel cocina", "Tomate"])
        self.assertEqual((self.wanted("leche"), self.wanted("pan"), self.wanted("papel cocina")), (3, 2, 1))
        self.assertIn("Quitado", self.send("Quita leche de la lista de la compra")[1])
        self.assertEqual(self.wanted("leche"), 0)

    def test_amounts_stay_expenses_and_empty_orders_ask(self):
        from .models import TelegramBasket
        self.send("Anota taxi 12,30")  # abre el borrador de gasto, como siempre
        self.assertTrue(TelegramBasket.objects.filter(account=self.account).exists())
        self.assertIn("Dime qué quieres apuntar", self.send("Agrega a la lista de compra")[1])
        for text in ("Necesito ayuda", "compra hecha", "Anota que mañana viene el fontanero", "Añade una tarea"):
            self.send(text)
        self.assertEqual(list(Product.objects.filter(family=self.family).values_list("name", flat=True)), ["Leche"])

    def test_new_products_get_their_section(self):
        self.send("Apunta papel cocina y tomates")
        aisles = dict(Product.objects.filter(family=self.family).values_list("name", "aisle"))
        self.assertEqual((aisles["Papel cocina"], aisles["Tomates"]), ("Limpieza", "Fruta y verdura"))

    @override_settings(OPENAI_API_KEY="test", TELEGRAM_VOICE_MODEL="test-model")
    def test_voice_note_is_handled_like_text(self):
        bot = Mock(base="https://api.telegram.org/botX/")
        bot.call.return_value = {"file_path": "voice/file_1.oga", "file_size": 100}
        bot.opener.open.return_value.__enter__.return_value.read.return_value = b"audio"
        answer = io.BytesIO(json.dumps({"text": "Apunta pan y huevos."}).encode())
        response = MagicMock()
        response.__enter__.return_value = answer
        with patch("household.voice.urlopen", return_value=response):
            reply = self.send(voice={"file_id": "abc", "duration": 3, "file_size": 100}, bot=bot)[1]
        self.assertIn("«Apunta pan y huevos»", reply)
        self.assertEqual((self.wanted("pan"), self.wanted("huevos")), (1, 1))

    @override_settings(OPENAI_API_KEY="")
    def test_voice_disabled_without_key(self):
        reply = self.send(voice={"file_id": "abc", "duration": 3}, bot=Mock())[1]
        self.assertIn("no están activadas", reply)

    @override_settings(OPENAI_API_KEY="test", TELEGRAM_VOICE_MODEL="test-model")
    def test_long_voice_note_is_rejected_before_download(self):
        bot = Mock()
        with self.assertRaises(Exception):
            transcribe(bot, {"file_id": "abc", "duration": 600})
        bot.call.assert_not_called()


class HouseholdExtrasTests(TestCase):
    """Borrado, stock mínimo, repetición, lenguaje natural y compra múltiple."""

    def setUp(self):
        self.user = User.objects.create_user("extras-user")
        self.family = self.user.profile.family
        self.client.force_login(self.user)

    def command(self, message):
        return self.client.post("/api/household/command/", {"message": message}, content_type="application/json")

    def patch(self, path, body):
        return self.client.patch("/api/household/" + path + "/", body, content_type="application/json")

    def test_delete_is_scoped_to_the_family(self):
        mine = Product.objects.create(family=self.family, name="Arroz")
        other = User.objects.create_user("extras-other")
        theirs = Product.objects.create(family=other.profile.family, name="Arroz")
        self.assertEqual(self.client.delete(f"/api/household/products/{theirs.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/household/products/{mine.pk}/").status_code, 204)
        self.assertTrue(Product.objects.filter(pk=theirs.pk).exists())

    def test_min_stock_puts_the_product_back_on_the_list(self):
        product = Product.objects.create(family=self.family, name="Café", stock=3, min_stock=2)
        self.patch(f"products/{product.pk}", {"stock": 0, "version": 1})
        product.refresh_from_db()
        self.assertEqual(product.wanted, 2)

    def test_natural_reminder_and_repeat(self):
        reply = self.command("Recuérdame cada martes a las 20:00 sacar el vidrio").json()["reply"]
        from .models import Task
        task = Task.objects.get()
        self.assertEqual((task.title, task.repeat), ("Sacar el vidrio", "weekly"))
        self.assertIn("se repite cada semana", reply)
        self.assertEqual(self.patch(f"tasks/{task.pk}", {"state": "done"}).status_code, 200)
        following = Task.objects.exclude(pk=task.pk).get()
        self.assertEqual(following.state, "open")
        self.assertGreater(following.remind_at, task.remind_at)
        self.patch(f"tasks/{task.pk}", {"notes": "x"})
        self.assertEqual(Task.objects.count(), 2)

    def test_purchase_of_several_products_without_quantity(self):
        milk = Product.objects.create(family=self.family, name="Leche", wanted=3)
        bread = Product.objects.create(family=self.family, name="Pan", wanted=0)
        reply = self.command("Compré leche y 2 pan").json()["reply"]
        self.assertEqual(self.command(reply.split("Para aceptar: ")[1]).status_code, 200)
        milk.refresh_from_db(), bread.refresh_from_db()
        self.assertEqual((milk.stock, milk.wanted, bread.stock), (3, 0, 2))

    def test_remove_from_list(self):
        Product.objects.create(family=self.family, name="Leche", wanted=3)
        self.assertIn("Quitado", self.command("Quita leche de la lista").json()["reply"])
        self.assertEqual(Product.objects.get().wanted, 0)

    def test_list_field_that_prefixes_apunta(self):
        # El campo «Añadir a la lista» de la web envía "Apunta " + lo escrito.
        self.command("Apunta Agrega a la lista de compra Papel cocina")
        self.assertEqual(Product.objects.get().name, "Papel cocina")

    def test_section_is_filled_on_create_and_manual_aisle_is_kept(self):
        post = lambda body: self.client.post("/api/household/products/", body, content_type="application/json").json()
        self.assertEqual(post({"name": "Yogures"})["aisle"], "Lácteos y huevos")
        self.assertEqual(post({"name": "Detergente", "aisle": "Pasillo 7"})["aisle"], "Pasillo 7")
        self.assertEqual(post({"name": "Cosa rara"})["aisle"], "")  # «Otros» no se guarda: queda vacío
        from .commands import HELP
        for text in ("Compra Mercadona 23,40", "Compra leche 2,50", "Anota taxi 12,30"):
            self.assertEqual(self.command(text).json()["reply"], HELP)
        self.assertEqual(Product.objects.count(), 3)
        product = Product.objects.get(name="Yogures")
        # Cambiarlo o vaciarlo a mano se respeta: no se vuelve a calcular al guardar.
        self.assertEqual(self.patch(f"products/{product.pk}", {"aisle": "", "version": 1}).json()["aisle"], "")
        self.assertEqual(self.patch(f"products/{product.pk}", {"aisle": "Lidl", "version": 2}).json()["aisle"], "Lidl")
