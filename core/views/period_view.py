from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import IncomePlan, Profile
from core.period_rules import shift
from core.periods import current_label, describe


class PeriodSettingsSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["calendar", "payday"])
    payday_hint = serializers.IntegerField(min_value=1, max_value=31, required=False)


def payload(family):
    return {
        "mode": family.period_mode,
        "payday_hint": family.payday_hint,
        "since": ({"year": family.payday_since_year, "month": family.payday_since_month}
                  if family.payday_since_year else None),
        "current": describe(family, *current_label(family)),
        "payroll_plans": IncomePlan.objects.filter(family=family, active=True, opens_period=True).count(),
    }


class PeriodView(APIView):
    """Cómo empieza el mes de la familia y cuál es el periodo en curso."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_object_or_404(Profile, user=request.user).family
        data = payload(family)
        # ?year=&month= añade las fechas de ese periodo concreto.
        try:
            year, month = int(request.query_params["year"]), int(request.query_params["month"])
        except (KeyError, ValueError):
            return Response(data)
        if 1 <= year <= 9999 and 1 <= month <= 12:
            data["window"] = describe(family, year, month)
        return Response(data)

    def patch(self, request):
        profile = get_object_or_404(Profile, user=request.user)
        if profile.role != "admin":
            raise PermissionDenied("Solo un administrador puede cambiar cómo empieza el mes.")
        data = PeriodSettingsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        family = profile.family
        family.payday_hint = data.validated_data.get("payday_hint", family.payday_hint)
        if data.validated_data["mode"] == "payday" and family.period_mode != "payday":
            # Rige desde el periodo siguiente al mes natural en curso: el histórico no se toca.
            if not family.payday_since_year:
                today = timezone.localdate()
                family.payday_since_year, family.payday_since_month = shift(today.year, today.month, 1)
        family.period_mode = data.validated_data["mode"]
        family.save(update_fields=["period_mode", "payday_hint", "payday_since_year", "payday_since_month"])
        return Response(payload(family))
