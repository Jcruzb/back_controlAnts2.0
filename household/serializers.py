from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Product, Task, WatchItem


class ProductSerializer(serializers.ModelSerializer):
    stock = serializers.IntegerField(min_value=0, max_value=1000000, required=False)
    wanted = serializers.IntegerField(min_value=0, max_value=1000000, required=False)
    min_stock = serializers.IntegerField(min_value=0, max_value=1000000, required=False)
    # Último precio por tienda y cambio apreciable (%), de household.prices.summary.
    prices = serializers.SerializerMethodField()

    # {"every", "since"} si por la tendencia de compras ya toca reponerlo o comprobarlo.
    rhythm = serializers.SerializerMethodField()

    def get_prices(self, obj):
        return self.context.get("prices", {}).get(obj.pk)

    def get_rhythm(self, obj):
        return self.context.get("rhythm", {}).get(obj.pk)

    class Meta:
        model = Product
        fields = ["id", "name", "unit", "location", "stock", "wanted", "version",
                  "min_stock", "expires_on", "aisle", "last_price", "last_store", "last_bought", "prices", "rhythm", "checked_on"]
        read_only_fields = ["version", "last_price", "last_store", "last_bought"]


class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = ["id", "title", "notes", "repeat", "assignee", "state", "remind_at", "frozen_product",
                  "portions", "transferred_at", "accepted_at"]
        read_only_fields = ["transferred_at", "accepted_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["frozen_product"].queryset = Product.objects.filter(
            family=self.context["family"], location=Product.Location.FREEZER)
        self.fields["assignee"].queryset = get_user_model().objects.filter(
            profile__family=self.context["family"], is_active=True)

    def validate(self, attrs):
        if self.instance and ("frozen_product" in attrs or "portions" in attrs):
            raise serializers.ValidationError("El alimento de un aviso creado no se puede sustituir.")
        if not self.instance:
            product = attrs.get("frozen_product")
            portions = attrs.get("portions", 0)
            if product and not (1 <= portions <= product.stock):
                raise serializers.ValidationError("Comprueba las existencias del congelador.")
            if portions and not product:
                raise serializers.ValidationError("Selecciona el alimento para descongelar.")
            if product and attrs.get("state") == Task.State.DONE:
                raise serializers.ValidationError("Crea el aviso pendiente antes de confirmar el traslado.")
            if product and attrs.get("repeat"):
                raise serializers.ValidationError("Un aviso de descongelación no se puede repetir.")
        elif attrs.get("repeat") and self.instance.frozen_product_id:
            raise serializers.ValidationError("Un aviso de descongelación no se puede repetir.")
        return attrs


class WatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = WatchItem
        fields = ["id", "title", "kind", "recommended_by", "watched"]


class LineSerializer(serializers.Serializer):
    product = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=1000000)
    version = serializers.IntegerField(min_value=1)


class NewExpense(serializers.Serializer):
    payer = serializers.IntegerField(min_value=1, required=False)
    date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    category = serializers.IntegerField(min_value=1)
    description = serializers.CharField(max_length=255, default="Compra del hogar")


class CheckoutSerializer(serializers.Serializer):
    key = serializers.UUIDField()
    lines = LineSerializer(many=True, allow_empty=False, max_length=200)
    existing_expense = serializers.IntegerField(min_value=1, required=False)
    new_expense = NewExpense(required=False)

    def validate(self, data):
        if "existing_expense" in data and "new_expense" in data:
            raise serializers.ValidationError("Elige un único gasto.")
        ids = [row["product"] for row in data["lines"]]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Producto repetido en la compra.")
        return data
