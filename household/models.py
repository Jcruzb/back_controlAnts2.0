from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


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

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(Lower("name"), "family", "location",
                                               name="household_product_location")]


class Purchase(FamilyRecord):
    key = models.UUIDField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    request_data = models.JSONField()
    expense = models.OneToOneField("core.Expense", null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["family", "key"], name="household_purchase_key")]


class Task(FamilyRecord):
    class State(models.TextChoices):
        OPEN = "open", "Pendiente"
        WAITING = "waiting", "En espera"
        DONE = "done", "Hecha"

    title = models.CharField(max_length=200)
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
