"""Сотрудники консоли для администратора: список, заведение, правка, блокировка (ADR-0002, #124).

Правила и блокировки — в ``support.staff_admin``; здесь формат запросов и ответов. Список в
журнал доступа не пишется: в нём нет данных клиентов. Изменения пишет модель (``staff_changed``).
uid Яндекса наружу не отдаётся: достаточно признака, что вход уже привязан.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import staff_admin as ops
from support.api.permissions import IsAdmin
from support.models import StaffMember
from support.services.visibility import StaffRole

_CAMEL = {"full_name": "fullName", "yandex_login": "yandexLogin"}
ROLES = [r.value for r in StaffRole]


class StaffSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    fullName = serializers.CharField(source="full_name")
    yandexLogin = serializers.CharField(source="yandex_login")
    role = serializers.ChoiceField(choices=ROLES)
    bound = serializers.SerializerMethodField()
    isBlocked = serializers.BooleanField(source="is_blocked")
    blockedAt = serializers.DateTimeField(source="blocked_at", allow_null=True)

    def get_bound(self, staff: StaffMember) -> bool:
        return staff.yandex_uid is not None


class NewStaffSerializer(serializers.Serializer[Any]):
    fullName = serializers.CharField(max_length=200)
    yandexLogin = serializers.CharField(max_length=254)
    role = serializers.ChoiceField(choices=ROLES)


class StaffChangesSerializer(serializers.Serializer[Any]):
    fullName = serializers.CharField(max_length=200, required=False)
    yandexLogin = serializers.CharField(max_length=254, required=False)
    role = serializers.ChoiceField(choices=ROLES, required=False)


def _actor(request: Request) -> StaffMember:
    assert isinstance(request.user, StaffMember)  # IsAdmin
    return request.user


def _run(action: Any) -> StaffMember:
    """Выполнить операцию и перевести ошибки правил в ответы API."""
    try:
        staff: StaffMember = action()
    except StaffMember.DoesNotExist:
        raise Http404 from None
    except ops.NotAdminError as error:
        raise PermissionDenied(str(error)) from None
    except ops.StaffRuleError as error:
        raise ValidationError({"detail": str(error)}) from None
    except DjangoValidationError as error:
        raise ValidationError(
            {_CAMEL.get(k, k): v for k, v in error.message_dict.items()}
        ) from None
    return staff


class StaffListView(APIView):
    """Список сотрудников и заведение нового."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="staff_list",
        summary="Сотрудники консоли",
        description="Только администратор. Сначала действующие, затем по ФИО.",
        tags=["staff"],
        responses=StaffSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = StaffMember.objects.order_by("is_blocked", "full_name", "id")
        return Response(StaffSerializer(rows, many=True).data)

    @extend_schema(
        operation_id="staff_create",
        summary="Завести сотрудника",
        description=(
            "Логин — адрес в домене организации; занят, если совпадает имя до «@». Вход "
            "привяжется к аккаунту Яндекса при первом входе."
        ),
        tags=["staff"],
        request=NewStaffSerializer,
        responses={201: StaffSerializer},
    )
    def post(self, request: Request) -> Response:
        body = NewStaffSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        staff = _run(
            lambda: ops.create_staff(
                _actor(request), data["fullName"], data["yandexLogin"], data["role"]
            )
        )
        return Response(StaffSerializer(staff).data, status=status.HTTP_201_CREATED)


class StaffView(APIView):
    """Правка сотрудника: ФИО, логин до первого входа, роль без клиентов."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="staff_update",
        summary="Изменить сотрудника",
        description=(
            "Логин меняется только до первого входа. Роль не меняется, пока у сотрудника есть "
            "закрепления, замещения, незакрытые эскалации или открытые заявки; свою роль и "
            "роль последнего действующего администратора сменить нельзя."
        ),
        tags=["staff"],
        request=StaffChangesSerializer,
        responses=StaffSerializer,
    )
    def patch(self, request: Request, staff_id: UUID) -> Response:
        body = StaffChangesSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        changes = ops.StaffChanges(
            full_name=data.get("fullName"),
            yandex_login=data.get("yandexLogin"),
            role=data.get("role"),
        )
        staff = _run(lambda: ops.update_staff(_actor(request), staff_id, changes))
        return Response(StaffSerializer(staff).data)


_BLOCK_NOTE = (
    "Себя и последнего действующего администратора заблокировать нельзя. Повтор ничего не "
    "меняет. Яндекс 360 может заблокировать сотрудника и сам (ADR-0002)."
)


class StaffBlockView(APIView):
    """Заблокировать сотрудника: доступ закрывается со следующего запроса."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="staff_block",
        summary="Заблокировать сотрудника",
        description=_BLOCK_NOTE,
        tags=["staff"],
        request=None,
        responses=StaffSerializer,
    )
    def post(self, request: Request, staff_id: UUID) -> Response:
        staff = _run(lambda: ops.set_blocked(_actor(request), staff_id, blocked=True))
        return Response(StaffSerializer(staff).data)


class StaffUnblockView(APIView):
    """Разблокировать сотрудника; если он заблокирован и в Яндекс 360, сверка вернёт блокировку."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="staff_unblock",
        summary="Разблокировать сотрудника",
        tags=["staff"],
        request=None,
        responses=StaffSerializer,
    )
    def post(self, request: Request, staff_id: UUID) -> Response:
        staff = _run(lambda: ops.set_blocked(_actor(request), staff_id, blocked=False))
        return Response(StaffSerializer(staff).data)
