"""Дашборд руководителя на пилоте (WP9, ADR-0013).

Повторяет вызов фронта ``getDashboard``. Руководитель видит всю службу, оператор — свою строку.
Каждый просмотр — в журнал доступа: в ответе названия компаний и имена операторов.
"""

from __future__ import annotations

from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import dashboard
from support.api.permissions import IsDashboardViewer
from support.audit import acting_as, record
from support.models import AuditAction, StaffMember

ShareSchema = inline_serializer(
    "DashboardShare",
    {"count": serializers.IntegerField(), "total": serializers.IntegerField()},
    allow_null=True,
    help_text="Доля «count из total»; null — нет истории за период",
)
QualitySchema = inline_serializer(
    "DashboardQuality",
    {
        "historySince": serializers.DateTimeField(allow_null=True),
        "resolutionMedianMinutes": serializers.IntegerField(
            allow_null=True, help_text="Медиана рабочих минут до первого «Решено»"
        ),
        "handedOver": ShareSchema,
        "reopened": ShareSchema,
        "backlogNow": serializers.IntegerField(),
        "backlogAtStart": serializers.IntegerField(allow_null=True),
        "sections": serializers.ListField(
            child=inline_serializer(
                "DashboardSection",
                {
                    "code": serializers.CharField(),
                    "name": serializers.CharField(),
                    "count": serializers.IntegerField(),
                },
            )
        ),
        "noSection": serializers.IntegerField(),
        "timeToFirstValue": inline_serializer(
            "DashboardTimeToFirstValue",
            {
                "medianMinutes": serializers.IntegerField(
                    allow_null=True,
                    help_text="Медиана минут по часам от «Пространство готово» до «Первая ценность»",
                ),
                "companies": serializers.IntegerField(
                    help_text="Компании, дошедшие до «Первой ценности» в периоде"
                ),
            },
            help_text="Не зависит от истории обращений (#243)",
        ),
    },
    help_text="Показатели качества по истории обращений (#227, ADR-0013)",
)

DashboardSchema = inline_serializer(
    "Dashboard",
    {
        "scope": serializers.ChoiceField(choices=["service", "own"]),
        "summary": serializers.DictField(child=serializers.IntegerField()),
        "operators": serializers.ListField(child=serializers.DictField()),
        "attention": serializers.ListField(child=serializers.DictField()),
        "quality": QualitySchema,
    },
)


class DashboardView(APIView):
    """Итог, строки операторов за 30 дней и очередь внимания."""

    permission_classes = [IsDashboardViewer]

    @extend_schema(
        operation_id="dashboard",
        summary="Дашборд руководителя",
        description="Руководитель — вся служба, аккаунт-менеджер — своя строка; остальным 403.",
        tags=["dashboard"],
        responses=DashboardSchema,
    )
    def get(self, request: Request) -> Response:
        assert isinstance(request.user, StaffMember)  # IsDashboardViewer
        body = dashboard.build(request.user, timezone.now())
        with acting_as(request.user):
            record(AuditAction.DASHBOARD_VIEWED, details={"scope": body["scope"]})
        return Response(body)
