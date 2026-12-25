"""Закрепления компаний и замещения для руководителя (ADR-0002, #128).

Правила и блокировки — в ``support.staffing``; здесь формат запросов и ответов. Список компаний
с ответственными пишется в журнал как просмотр портфеля: это список клиентов. Изменения пишут
модели (``assignment_changed``, ``substitution_changed``) и перенос обращений (``ticket_changed``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import staffing as ops
from support.api.permissions import IsLead
from support.audit import acting_as, record
from support.models import AuditAction, ClientCompany, CompanyAssignment, StaffMember, Substitution
from support.services.visibility import StaffRole
from support.staff_admin import StaffRuleError


class PersonSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    fullName = serializers.CharField()


def _person(staff: StaffMember) -> dict[str, str]:
    return {"id": str(staff.pk), "fullName": staff.full_name}


def _actor(request: Request) -> StaffMember:
    assert isinstance(request.user, StaffMember)  # IsLead
    return request.user


def _run[T](action: Callable[[], T]) -> T:
    """Выполнить операцию и перевести ошибки правил в ответы API."""
    try:
        return action()
    except Substitution.DoesNotExist:
        raise Http404 from None
    except ops.NotLeadError as error:
        raise PermissionDenied(str(error)) from None
    except StaffRuleError as error:
        raise ValidationError({"detail": str(error)}) from None
    except DjangoValidationError as error:  # правила модели — 400, а не 500 (ревью #130)
        raise ValidationError({"detail": error.messages}) from None


class ManagersView(APIView):
    """GET /api/v1/staffing/managers/ — действующие аккаунт-менеджеры, включая отсутствующих."""

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="staffing_managers",
        summary="Аккаунт-менеджеры для закреплений и замещений",
        description="Только руководитель. Незаблокированные, по ФИО; отсутствующие тоже — им "
        "назначают замещения.",
        tags=["staffing"],
        responses=PersonSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        people = StaffMember.objects.filter(role=StaffRole.OPERATOR, is_blocked=False)
        return Response([_person(p) for p in people.order_by("full_name", "id")])


class SpecialistsView(APIView):
    """GET /api/v1/staffing/specialists/ — действующие коммерческие специалисты (#285)."""

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="staffing_specialists",
        summary="Коммерческие специалисты для замещений",
        description="Только руководитель. Незаблокированные, по ФИО; отсутствующие тоже — им "
        "назначают замещения.",
        tags=["staffing"],
        responses=PersonSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        people = StaffMember.objects.filter(role=StaffRole.COMMERCIAL, is_blocked=False)
        return Response([_person(p) for p in people.order_by("full_name", "id")])


class AssignmentRowSchema(serializers.Serializer[Any]):
    companyId = serializers.UUIDField()
    name = serializers.CharField()
    inn = serializers.CharField(allow_null=True)
    operator = PersonSchema(allow_null=True)
    since = serializers.DateTimeField(allow_null=True)


class AssignSerializer(serializers.Serializer[Any]):
    company = serializers.UUIDField()
    operator = serializers.UUIDField()


class AssignmentsView(APIView):
    """Компании с текущими аккаунт-менеджерами; закрепление и передача."""

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="assignments_list",
        summary="Закрепления компаний",
        description="Только руководитель. Компании, не удалённые в Core, по названию: текущий АМ и с какого "
        "момента, у свободной — null. Просмотр пишется в журнал как просмотр портфеля.",
        tags=["staffing"],
        responses=AssignmentRowSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        now = timezone.now()
        current = {
            a.company_id: a
            for a in CompanyAssignment.objects.filter(starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .select_related("operator")
        }
        rows = []
        for company in ClientCompany.objects.filter(removed_at=None).order_by("name", "id"):
            held = current.get(company.id)
            rows.append(
                {
                    "companyId": str(company.id),
                    "name": company.name,
                    "inn": company.inn,
                    "operator": _person(held.operator) if held else None,
                    "since": held.starts_at.isoformat() if held else None,
                }
            )
        with acting_as(request.user):
            record(AuditAction.PORTFOLIO_VIEWED, details={"view": "assignments"})
        return Response(rows)

    @extend_schema(
        operation_id="assignments_assign",
        summary="Закрепить или передать компанию",
        description="С текущего момента. При передаче открытые обращения прежнего АМ по компании "
        "переходят новому; эскалации остаются у инженера. Снять закрепление нельзя.",
        tags=["staffing"],
        request=AssignSerializer,
        responses={
            201: inline_serializer(
                "AssignResult",
                {
                    "companyId": serializers.UUIDField(),
                    "operator": PersonSchema(),
                    "movedTickets": serializers.IntegerField(),
                },
            )
        },
    )
    def post(self, request: Request) -> Response:
        body = AssignSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        result = _run(
            lambda: ops.assign_company(_actor(request), data["company"], data["operator"])
        )
        assignment = result.assignment
        return Response(
            {
                "companyId": str(assignment.company_id),
                "operator": _person(assignment.operator),
                "movedTickets": result.moved_tickets,
            },
            status=status.HTTP_201_CREATED,
        )


class SubstitutionSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    absent = serializers.SerializerMethodField()
    substitute = serializers.SerializerMethodField()
    startsAt = serializers.DateTimeField(source="starts_at")
    endsAt = serializers.DateTimeField(source="ends_at")

    def get_absent(self, row: Substitution) -> dict[str, str]:
        return _person(row.absent)

    def get_substitute(self, row: Substitution) -> dict[str, str]:
        return _person(row.substitute)


class NewSubstitutionSerializer(serializers.Serializer[Any]):
    absent = serializers.UUIDField()
    substitute = serializers.UUIDField()
    startsAt = serializers.DateTimeField()
    endsAt = serializers.DateTimeField()


class SubstitutionsView(APIView):
    """Идущие и будущие замещения; назначение нового."""

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="substitutions_list",
        summary="Замещения",
        description="Только руководитель. Идущие и будущие, без отменённых, по началу.",
        tags=["staffing"],
        responses=SubstitutionSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = (
            Substitution.objects.live()
            .filter(ends_at__gt=timezone.now())
            .select_related("absent", "substitute")
            .order_by("starts_at", "id")
        )
        return Response(SubstitutionSerializer(rows, many=True).data)

    @extend_schema(
        operation_id="substitutions_create",
        summary="Назначить замещение",
        description="Оба — действующие сотрудники одной роли: аккаунт-менеджеры или инженеры. "
        "Не задним числом. В пересекающийся период замещающий "
        "не может отсутствовать, а отсутствующий — замещать другого.",
        tags=["staffing"],
        request=NewSubstitutionSerializer,
        responses={201: SubstitutionSerializer},
    )
    def post(self, request: Request) -> Response:
        body = NewSubstitutionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        made = _run(
            lambda: ops.create_substitution(
                _actor(request),
                data["absent"],
                data["substitute"],
                data["startsAt"],
                data["endsAt"],
            )
        )
        return Response(SubstitutionSerializer(made).data, status=status.HTTP_201_CREATED)


class SubstitutionEndView(APIView):
    """POST /api/v1/substitutions/{id}/end/ — завершить идущее или отменить будущее."""

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="substitutions_end",
        summary="Завершить или отменить замещение",
        description="Идущее заканчивается сейчас; не начавшееся отменяется и пропадает из списка.",
        tags=["staffing"],
        request=None,
        responses=SubstitutionSerializer,
    )
    def post(self, request: Request, substitution_id: UUID) -> Response:
        ended = _run(lambda: ops.end_substitution(_actor(request), substitution_id))
        return Response(SubstitutionSerializer(ended).data)
