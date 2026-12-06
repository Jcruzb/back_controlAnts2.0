from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from core.serializers.family_member_serializer import display_name


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField(required=False, allow_blank=True)
    family_name = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate_username(self, value):
        username = value.strip()
        if not username:
            raise serializers.ValidationError("username is required")
        if User.objects.filter(username__iexact=username).exists():
            raise serializers.ValidationError("username already exists")
        return username

    def validate_email(self, value):
        email = value.strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("email already exists")
        return email

    def validate_password(self, value):
        validate_password(value)
        return value


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True)


class MeSerializer(serializers.ModelSerializer):
    username = serializers.CharField(read_only=True)
    first_name = serializers.CharField(required=False, max_length=40, error_messages={
        "blank": "Escribe tu nombre.",
        "null": "Escribe tu nombre.",
        "invalid": "El nombre no es válido.",
        "max_length": "El nombre no puede tener más de {max_length} caracteres.",
    })
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=60, error_messages={
        "null": "Los apellidos no son válidos.",
        "invalid": "Los apellidos no son válidos.",
        "max_length": "Los apellidos no pueden tener más de {max_length} caracteres.",
    })
    email = serializers.EmailField(required=False, allow_blank=True)
    display_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "display_name",
        ]
        read_only_fields = ["id", "username"]

    def get_display_name(self, obj):
        return display_name(obj)

    def validate_first_name(self, value):
        return " ".join(value.split())

    def validate_last_name(self, value):
        return " ".join(value.split())

    def validate_email(self, value):
        email = value.strip().lower()
        if email and self.instance is not None:
            qs = User.objects.exclude(pk=self.instance.pk)
            if qs.filter(email__iexact=email).exists():
                raise serializers.ValidationError("email already exists")
        return email


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password_confirm = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        request = self.context.get("request")
        user = getattr(request, "user", None)

        if user is None or not user.is_authenticated:
            raise serializers.ValidationError(
                {"detail": "Authentication credentials were not provided."}
            )

        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError(
                {"current_password": "Current password is incorrect."}
            )

        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError(
                {"new_password_confirm": "New password confirmation does not match."}
            )

        try:
            validate_password(attrs["new_password"], user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})

        return attrs

    def save(self, **kwargs):
        request = self.context["request"]
        user = request.user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user
