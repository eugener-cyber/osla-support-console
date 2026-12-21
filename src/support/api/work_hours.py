"""Рабочие часы службы: просмотр и изменение (#139, ADR-0009).

Правила — в ``support.work_hours``; здесь формат запросов и ответов. Изменение пишет в журнал
модель (``work_hours_changed``). Просмотр не журналируется: это настройка, а не данные клиентов.
"""

from __future__ import annotations

from typing import Any

from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import CanChangeWorkHours
from support.catalog.calendar import StoredCalendar
from support.models import StaffMember
from support.services.business_time import CalendarGapError, is_working_moment
from support.work_hours import (
    NotAllowedError,
    WorkHoursError,
    change_hours,
    current_hours,
    current_schedule,
)

WorkHoursSchema = inline_serializer(
    "WorkHours",
    {
        "dayStart": serializers.TimeField(format="%H:%M"),
        "dayEnd": serializers.TimeField(format="%H:%M"),
        "timezone": serializers.CharField(),
        "source": serializers.ChoiceField(choices=["environment", "console"]),
        "changedAt": serializers.DateTimeField(allow_null=True),
        "changedBy": inline_serializer(
            "WorkHoursAuthor",
            {"id": serializers.UUIDField(), "fullName": serializers.CharField()},
            allow_null=True,
        ),
    },
)


class HoursSerializer(serializers.Serializer[dict[str, Any]]):
    dayStart = serializers.TimeField(input_formats=["%H:%M"])
    dayEnd = serializers.TimeField(input_formats=["%H:%M"])


def _body() -> dict[str, Any]:
    hours = current_hours()
    last = hours.last
    return {
        "dayStart": hours.day_start.strftime("%H:%M"),
        "dayEnd": hours.day_end.strftime("%H:%M"),
        "timezone": hours.timezone,
        "source": "console" if last else "environment",
        "changedAt": last.changed_at if last else None,
        "changedBy": (
            {"id": str(last.changed_by.pk), "fullName": last.changed_by.full_name} if last else None
        ),
    }


class WorkHoursView(APIView):
    """GET/PUT /api/v1/work-hours/ — руководитель и администратор."""

    permission_classes = [CanChangeWorkHours]

    @extend_schema(
        operation_id="work_hours_get",
        summary="Рабочие часы службы",
        description=(
            "Руководитель и администратор. Часы, действующие сегодня, и кто менял их последним. "
            "Пока часы не меняли в консоли, они из окружения сервера (source=environment)."
        ),
        tags=["admin"],
        responses=WorkHoursSchema,
    )
    def get(self, request: Request) -> Response:
        return Response(_body())

    @extend_schema(
        operation_id="work_hours_change",
        summary="Изменить рабочие часы службы",
        description=(
            "Руководитель и администратор. Время ЧЧ:ММ с шагом 15 минут, конец позже начала. "
            "Новые часы действуют с сегодняшнего дня для новых обращений и заявок; сохранённые "
            "сроки не пересчитываются. Те же часы — ответ без новой записи."
        ),
        tags=["admin"],
        request=HoursSerializer,
        responses={
            200: WorkHoursSchema,
            400: OpenApiResponse(description="Неверное время"),
            403: OpenApiResponse(description="Не руководитель и не администратор"),
        },
    )
    def put(self, request: Request) -> Response:
        body = HoursSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        assert isinstance(request.user, StaffMember)  # CanChangeWorkHours
        try:
            change_hours(
                request.user, body.validated_data["dayStart"], body.validated_data["dayEnd"]
            )
        except WorkHoursError as error:
            raise ValidationError({"detail": str(error)}) from None
        except NotAllowedError as error:
            raise PermissionDenied(str(error)) from None
        return Response(_body())


WorkHoursNowSchema = inline_serializer(
    "WorkHoursNow",
    {
        "dayStart": serializers.TimeField(format="%H:%M"),
        "dayEnd": serializers.TimeField(format="%H:%M"),
        "timezone": serializers.CharField(),
        "workingNow": serializers.BooleanField(
            allow_null=True, help_text="null — производственного календаря на сегодня нет"
        ),
    },
)


class WorkHoursNowView(APIView):
    """GET /api/v1/work-hours/now/ — часы службы и идёт ли сейчас рабочее время (#180).

    Любому активному сотруднику: строка в шапке консоли. Рабочее ли время — по тем же графику и
    производственному календарю, что сроки обращений (``open_ticket``).
    """

    @extend_schema(
        operation_id="work_hours_now",
        summary="Рабочие часы сейчас",
        description="Любой активный сотрудник. Без истории изменений и автора.",
        tags=["admin"],
        responses=WorkHoursNowSchema,
    )
    def get(self, request: Request) -> Response:
        hours = current_hours()
        try:
            working: bool | None = is_working_moment(
                timezone.now(), current_schedule(), StoredCalendar()
            )
        except CalendarGapError:
            working = None
        return Response(
            {
                "dayStart": hours.day_start.strftime("%H:%M"),
                "dayEnd": hours.day_end.strftime("%H:%M"),
                "timezone": hours.timezone,
                "workingNow": working,
            }
        )
