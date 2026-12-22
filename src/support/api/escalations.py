"""Эскалации на L3 (#210, ADR-0002): список в карточке компании, открытие, продление, закрытие.

Правила и блокировки — в ``support.escalations``; здесь формат запросов и ответов. Изменения
пишет модель (``escalation_changed``). Чужая компания или эскалация — 404, как у карточки.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import escalations as ops
from support.api.permissions import CanEscalate, IsActiveStaff
from support.api.staffing import PersonSchema, _person
from support.models import ClientCompany, Escalation, StaffMember
from support.services.visibility import StaffRole
from support.staff_admin import StaffRuleError


class EscalationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Конфликт эскалации"


class EscalationSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    companyId = serializers.UUIDField()
    engineer = PersonSchema()
    openedBy = PersonSchema()
    openedAt = serializers.DateTimeField()
    dueAt = serializers.DateTimeField()
    closedAt = serializers.DateTimeField(allow_null=True)


class NewEscalationSerializer(serializers.Serializer[dict[str, Any]]):
    engineerId = serializers.UUIDField()
    dueAt = serializers.DateTimeField()


class ExtendSerializer(serializers.Serializer[dict[str, Any]]):
    dueAt = serializers.DateTimeField()


def _row(escalation: Escalation) -> dict[str, Any]:
    return {
        "id": str(escalation.pk),
        "companyId": str(escalation.company_id),
        "engineer": _person(escalation.engineer),
        "openedBy": _person(escalation.opened_by),
        "openedAt": escalation.opened_at,
        "dueAt": escalation.due_at,
        "closedAt": escalation.closed_at,
    }


def _actor(request: Request) -> StaffMember:
    assert isinstance(request.user, StaffMember)  # IsActiveStaff
    return request.user


def _run[T](action: Callable[[], T]) -> T:
    """Выполнить операцию и перевести ошибки правил в ответы API."""
    try:
        return action()
    except (ClientCompany.DoesNotExist, Escalation.DoesNotExist):
        raise Http404 from None
    except ops.EscalationForbiddenError as error:
        raise PermissionDenied(str(error)) from None
    except ops.EscalationConflictError as error:
        raise EscalationConflict(str(error)) from None
    except StaffRuleError as error:
        raise ValidationError({"detail": str(error)}) from None


class EngineersView(APIView):
    """GET /api/v1/staffing/engineers/ — действующие инженеры L3 для выбора."""

    permission_classes = [CanEscalate]

    @extend_schema(operation_id="staffing_engineers", summary="Инженеры L3 для эскалации",
                   description="Руководитель и аккаунт-менеджер. Незаблокированные, по ФИО.",
                   tags=["escalations"], responses=PersonSchema(many=True))  # fmt: skip
    def get(self, request: Request) -> Response:
        people = StaffMember.objects.filter(role=StaffRole.ENGINEER, is_blocked=False)
        return Response([_person(p) for p in people.order_by("full_name", "id")])


class CompanyEscalationsView(APIView):
    """GET и POST /api/v1/companies/<id>/escalations/."""

    permission_classes = [IsActiveStaff]

    @extend_schema(operation_id="escalations_list", summary="Эскалации компании",
                   description="Всем, кому видна компания; новые сверху. Чужая — 404.",
                   tags=["escalations"], responses=EscalationSchema(many=True))  # fmt: skip
    def get(self, request: Request, company_id: UUID) -> Response:
        rows = _run(lambda: ops.company_escalations(_actor(request), company_id, timezone.now()))
        return Response([_row(row) for row in rows])

    @extend_schema(operation_id="escalations_open", summary="Эскалировать на L3",
                   description="Руководитель или аккаунт-менеджер компании. Срок — позже текущего "
                   "момента, не дальше 30 дней. Уже открытая на этого инженера — 409.",
                   tags=["escalations"], request=NewEscalationSerializer,
                   responses={201: EscalationSchema})  # fmt: skip
    def post(self, request: Request, company_id: UUID) -> Response:
        body = NewEscalationSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        engineer, due = body.validated_data["engineerId"], body.validated_data["dueAt"]
        made = _run(
            lambda: ops.open_escalation(_actor(request), company_id, engineer, due, timezone.now())
        )
        return Response(_row(made), status=status.HTTP_201_CREATED)


class EscalationExtendView(APIView):
    """POST /api/v1/escalations/<id>/extend/ — новый срок незакрытой эскалации."""

    permission_classes = [IsActiveStaff]

    @extend_schema(operation_id="escalations_extend", summary="Продлить эскалацию",
                   tags=["escalations"], request=ExtendSerializer,
                   responses=EscalationSchema)  # fmt: skip
    def post(self, request: Request, escalation_id: UUID) -> Response:
        body = ExtendSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        due = body.validated_data["dueAt"]
        extended = _run(
            lambda: ops.extend_escalation(_actor(request), escalation_id, due, timezone.now())
        )
        return Response(_row(extended))


class EscalationCloseView(APIView):
    """POST /api/v1/escalations/<id>/close/ — закрыть; повтор ничего не меняет."""

    permission_classes = [IsActiveStaff]

    @extend_schema(operation_id="escalations_close", summary="Закрыть эскалацию",
                   tags=["escalations"], request=None, responses=EscalationSchema)  # fmt: skip
    def post(self, request: Request, escalation_id: UUID) -> Response:
        closed = _run(lambda: ops.close_escalation(_actor(request), escalation_id, timezone.now()))
        return Response(_row(closed))
