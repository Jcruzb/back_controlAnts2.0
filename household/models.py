from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from .section_rules import section_for


class FamilyRecord(models.Model):
    family = models.ForeignKey("core.Family", on_delete=models.CASCADE)

    class Meta:
        abstract = True


class Product(FamilyRecord):
    class Location(models.TextChoices):
        PANTRY = "pantry", "Despensa"
        FRIDGE = "fridge", "Nevera"
        FREEZER = "freezer", "Congelador"

    name = models.CharField(max_length=100)
    unit = models.CharField(max_length=20, default="unidades")
    location = models.CharField(max_length=12, choices=Location.choices, default=Location.PANTRY)
    stock = models.PositiveIntegerField(default=0)
    wanted = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    # Below this stock the product goes back to the shopping list by itself. 0 switches it off.
    min_stock = models.PositiveIntegerField(default=0)
    expires_on = models.DateField(null=True, blank=True)
    aisle = models.CharField(max_length=40, blank=True)
    # Último precio por unidad visto en un ticket, y dónde y cuándo.
    last_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    last_store = models.CharField(max_length=40, blank=True)
    last_bought = models.DateField(null=True, blank=True)
    # Última vez que alguien confirmó que aún queda: aplaza la pregunta de despensa.
    checked_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(Lower("name"), "family", "location",
                                               name="household_product_location")]

    def save(self, *args, **kwargs):
        # Sección del súper automática al crear (ticket, chat, API…). Solo si viene vacía:
        # el pasillo que alguien pone o cambia a mano se respeta siempre.
        # Lo que la regla no reconoce se deja vacío (el frontend lo muestra como «Otros»).
        if self._state.adding and not self.aisle:
            section = section_for(self.name)
            self.aisle = "" if section == "Otros" else section
        super().save(*args, **kwargs)


class Purchase(FamilyRecord):
    key = models.UUIDField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    request_data = models.JSONField()
    expense = models.OneToOneField("core.Expense", null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)
    # Tienda, fecha y total del ticket: avisa si se envía dos veces la misma compra.
    fingerprint = models.CharField(max_length=80, blank=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["family", "key"], name="household_purchase_key")]


class PriceRecord(FamilyRecord):
    """Precio visto en un ticket. Con ellos se compara entre tiendas y se detectan subidas."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="prices")
    store = models.CharField(max_length=40)
    day = models.DateField()
    price = models.DecimalField(max_digits=8, decimal_places=2)
    per_kilo = models.BooleanField(default=False)  # precio por kilo en lugar de por unidad
    kilos = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-day", "-pk"]
        indexes = [models.Index(fields=["family", "product", "-day"], name="household_price_recent")]


class Notice(FamilyRecord):
    """Aviso ya enviado, para no repetirlo (resumen semanal, umbral de presupuesto…)."""
    account = models.ForeignKey("TelegramAccount", on_delete=models.CASCADE)
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=40)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["account", "kind", "key"], name="household_notice_once")]


class ReceiptAlias(FamilyRecord):
    """Lo aprendido de un ticket: «LECHE SEMI SIN 1L» en Carrefour es el producto Leche.

    Sin producto significa «esta línea no va al inventario» (bolsas, regalos…).
    """
    store = models.CharField(max_length=40)
    text = models.CharField(max_length=120)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["family", "store", "text"], name="household_receipt_alias")]


class ReceiptScan(FamilyRecord):
    """Datos leídos de un ticket, a la espera de confirmación. El archivo no se guarda."""
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, db_index=True)
    source = models.CharField(max_length=8)  # rules, ocr o ai
    data = models.JSONField()
    key = models.UUIDField()
    created = models.DateTimeField(auto_now_add=True)
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.SET_NULL)


class Task(FamilyRecord):
    class State(models.TextChoices):
        OPEN = "open", "Pendiente"
        WAITING = "waiting", "En espera"
        DONE = "done", "Hecha"

    class Repeat(models.TextChoices):
        NEVER = "", "No se repite"
        DAILY = "daily", "Cada día"
        WEEKLY = "weekly", "Cada semana"
        MONTHLY = "monthly", "Cada mes"
        YEARLY = "yearly", "Cada año"

    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True, max_length=1000)
    repeat = models.CharField(max_length=8, choices=Repeat.choices, blank=True, default="")
    frozen_product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL)
    portions = models.PositiveIntegerField(default=0)
    transferred_at = models.DateTimeField(null=True, blank=True)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.SET_NULL)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    accepted_at = models.DateTimeField(null=True, blank=True)
    remind_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-pk"]


class WatchItem(FamilyRecord):
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=[
        ("film", "Película"), ("series", "Serie"), ("other", "Otro")])
    recommended_by = models.CharField(max_length=100, blank=True)
    watched = models.BooleanField(default=False)

    class Meta:
        ordering = ["watched", "-pk"]


class TelegramAccount(FamilyRecord):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    chat_id = models.BigIntegerField(unique=True, null=True)
    code_hash = models.CharField(max_length=64, blank=True)
    expires = models.DateTimeField(null=True)


class PreviousTelegramLink(models.Model):
    account = models.ForeignKey(TelegramAccount, on_delete=models.CASCADE)
    code_hash = models.CharField(max_length=64, unique=True)
    expires = models.DateTimeField(db_index=True)


class ReminderDelivery(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    account = models.ForeignKey(TelegramAccount, on_delete=models.CASCADE)
    scheduled = models.DateTimeField()
    sent = models.BooleanField(default=False)
    retry_at = models.DateTimeField(null=True)
    failures = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "account", "scheduled"],
                                               name="household_reminder_once")]


class BotCursor(models.Model):
    next_update = models.BigIntegerField(default=0)
    last_update_at = models.DateTimeField(null=True)


class ShoppingDraft(FamilyRecord):
    """Short-lived individual confirmation from Nilo or Telegram."""
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    key = models.UUIDField(unique=True)
    expires = models.DateTimeField()
    # Further lines of the same proposal: [{"product": id, "quantity": n, "version": v}]
    extra = models.JSONField(default=list, blank=True)


class TelegramBasket(models.Model):
    account = models.OneToOneField(TelegramAccount, on_delete=models.CASCADE)
    contents = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=1)


class AssignmentNotice(models.Model):
    task = models.OneToOneField(Task, on_delete=models.CASCADE)
    account = models.ForeignKey(TelegramAccount, on_delete=models.CASCADE)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    retry_at = models.DateTimeField(db_index=True)
    failures = models.PositiveIntegerField(default=0)


class SavedItem(FamilyRecord):
    class Collection(models.TextChoices):
        PARTY = "party", "Cumple de Joy"
        JOY = "joy", "Recetas de Joy"
        FOOD = "food", "Recetas de casa"
        BOOK = "book", "Libros"

    collection = models.CharField(max_length=8, choices=Collection.choices)
    url = models.URLField(max_length=1500, blank=True)
    title = models.CharField(max_length=180)
    notes = models.TextField(blank=True, max_length=3000)
    author = models.CharField(max_length=120, blank=True)
    ingredients = models.TextField(blank=True, max_length=2000)
    egg = models.CharField(max_length=8, default="unknown")
    kiwi = models.CharField(max_length=8, default="unknown")
    status = models.CharField(max_length=12, default="saved")
    created = models.DateTimeField(auto_now_add=True)
    saved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-pk"]
        constraints = [models.UniqueConstraint(fields=["family","url"], condition=~models.Q(url=""), name="unique_home_saved_url")]


class SavePrompt(models.Model):
    account = models.OneToOneField(TelegramAccount, on_delete=models.CASCADE)
    nonce = models.CharField(max_length=12)
    url = models.URLField(max_length=1500)
    title = models.CharField(max_length=180)
    family = models.ForeignKey("core.Family", on_delete=models.CASCADE)
    expires = models.DateTimeField()


class ReaderDevice(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    code = models.CharField(max_length=12, unique=True, null=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    family = models.ForeignKey("core.Family", null=True, on_delete=models.CASCADE)
    expires = models.DateTimeField()
