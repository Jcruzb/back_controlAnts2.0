from rest_framework import serializers

from django.contrib.auth.models import User


def display_name(user):
    """Nombre de persona para mostrar: nombre y apellidos, si no el nombre, si no el usuario."""
    return user.get_full_name().strip() or user.username


class FamilyMemberSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    role = serializers.CharField(source="profile.role", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "display_name",
            "role",
        ]

    def get_display_name(self, obj):
        return display_name(obj)
