import hashlib
import os
import secrets
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import Profile
from .assignments import queue_assignment
from .commands import interpret
from .models import PreviousTelegramLink, TelegramBasket, Product, Task, TelegramAccount, WatchItem
from .prices import summary as price_summary
from .rhythm import due_products
from .serializers import CheckoutSerializer, ProductSerializer, TaskSerializer, WatchSerializer
from .tasks import schedule_next, transfer_if_completed
from .shopping import Conflict, checkout, lock_family


def family_for(user):
    return get_object_or_404(Profile, user=user).family


class HouseholdCollection(mixins.ListModelMixin, mixins.CreateModelMixin,
                          mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    http_method_names = ["get", "post", "patch", "delete", "options", "head"]
    pagination_class = None

    def get_queryset(self):
        return self.serializer_class.Meta.model.objects.filter(family=family_for(self.request.user))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "family": family_for(self.request.user)}

    def perform_create(self, serializer):
        serializer.save(family=family_for(self.request.user))

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        lock_family(family_for(request.user))
        obj = get_object_or_404(self.get_queryset().select_for_update(of=("self",)), pk=kwargs["pk"])
        serializer = self.get_serializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        lock_family(family_for(request.user))
        obj = get_object_or_404(self.get_queryset().select_for_update(of=("self",)), pk=kwargs["pk"])
        self.perform_destroy(obj)
        return Response(status=204)


class Products(HouseholdCollection):
    serializer_class = ProductSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.action == "list":
            context["prices"] = price_summary(context["family"])
            context["rhythm"] = due_products(context["family"])
        return context

    def save_product(self, serializer, **extra):
        family = family_for(self.request.user)
        current = serializer.instance
        name = serializer.validated_data.get("name", getattr(current, "name", ""))
        location = serializer.validated_data.get("location", getattr(current, "location", Product.Location.PANTRY))
        if Product.objects.filter(family=family, name__iexact=name, location=location).exclude(
                pk=getattr(current, "pk", None)).exists():
            raise Conflict("El producto ya existe en esa ubicación.")
        product = serializer.save(family=family, **extra)
        # Stock mínimo: al bajar de ese nivel, vuelve solo a la lista con lo que falta.
        data = serializer.validated_data
        if product.min_stock and ("stock" in data or "min_stock" in data) and "wanted" not in data:
            missing = product.min_stock - product.stock
            if missing > product.wanted:
                product.wanted = missing
                product.save(update_fields=["wanted"])

    @transaction.atomic
    def perform_create(self, serializer):
        lock_family(family_for(self.request.user))
        self.save_product(serializer)

    def perform_update(self, serializer):
        version = serializer.instance.version
        if self.request.data.get("version") != version:
            raise Conflict()
        self.save_product(serializer, version=version + 1)


class Tasks(HouseholdCollection):
    serializer_class = TaskSerializer


    @transaction.atomic
    def perform_create(self, serializer):
        task = serializer.save(family=family_for(self.request.user))
        queue_assignment(task, self.request.user, None)

    def perform_update(self, serializer):
        previous = serializer.instance.assignee_id
        was_done = serializer.instance.state == Task.State.DONE
        task = serializer.save()
        transfer_if_completed(task)
        if not was_done:
            schedule_next(task)
        queue_assignment(task, self.request.user, previous)


class Watchlist(HouseholdCollection):
    serializer_class = WatchSerializer


@api_view(["POST"])
def confirm_purchase(request):
    serializer = CheckoutSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    receipt, created = checkout(request.user, family_for(request.user), serializer.validated_data)
    return Response({"id": receipt.pk, "expense": receipt.expense_id}, status=201 if created else 200)


@api_view(["POST"])
def command(request):
    message = serializers.CharField(max_length=500).run_validation(request.data.get("message"))
    return Response({"reply": interpret(request.user, family_for(request.user), message)})


@api_view(["GET", "POST", "DELETE"])
@transaction.atomic
def telegram_account(request):
    family = family_for(request.user)
    username = os.environ.get("TELEGRAM_BOT_USERNAME", "").lstrip("@")
    configured = bool(username and os.environ.get("TELEGRAM_BOT_TOKEN"))
    if request.method == "GET":
        linked = TelegramAccount.objects.filter(user=request.user, family=family, chat_id__isnull=False).exists()
        return Response({"linked": linked, "configured": configured})
    lock_family(family)
    if request.method == "DELETE":
        TelegramAccount.objects.filter(user=request.user).delete()
        return Response(status=204)
    if not configured:
        return Response({"detail": "Telegram está pendiente de configurar."}, status=503)
    code = secrets.token_urlsafe(24)
    account, _ = TelegramAccount.objects.select_for_update().get_or_create(user=request.user, defaults={"family": family})
    now = timezone.now()
    PreviousTelegramLink.objects.filter(expires__lte=now).delete()
    if account.family_id != family.pk:
        TelegramBasket.objects.filter(account=account).delete()
        PreviousTelegramLink.objects.filter(account=account).delete()
        account.family = family
        account.chat_id = None
    elif account.chat_id is not None:
        return Response({"detail": "Tu cuenta ya está vinculada."}, status=409)
    elif account.code_hash and account.expires and account.expires > now:
        PreviousTelegramLink.objects.create(account=account, code_hash=account.code_hash, expires=account.expires)
    account.code_hash = hashlib.sha256(code.encode()).hexdigest()
    account.expires = now + timedelta(minutes=10)
    account.save()
    return Response({"url": f"https://t.me/{username}?start={code}"})
