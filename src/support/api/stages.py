"""Ручная отметка об этапах 1–2 воронки: заявка подана, организация проверена (ADR-0012).

Данных о заявке и проверке организации в ASU нет. Отметку ставит руководитель или
аккаунт-менеджер компании (ADR-0015): права — ``CanMarkStages``, чья компания — область
видимости (ADR-0002). Аккаунт-менеджер может исправить и снять и отметку руководителя у своего
клиента. Каждое изменение — в журнал доступа с прежней и новой датой и автором.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Min
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import CanMarkStages
from support.audit import acting_as, record
from support.funnel.stages import MANUAL_STAGES, stage_by_number
from support.models import Application, AuditAction, ClientCompany, CompanyStage, StaffMember
from support.scope import ensure_visible, scope_for
from support.services.applications import ApplicationStatus
from support.services.funnel import CLOCK_SKEW, Stage


class MarkSerializer(serializers.Serializer[Any]):
    reachedAt = serializers.DateTimeField()


MarkSchema = inline_serializer(
    "CompanyStageMark",
    {"stage": serializers.IntegerField(), "reachedAt": serializers.DateTimeField()},
)


def _target(request: Request, company_id: UUID, number: int) -> tuple[ClientCompany, Stage]:
    ensure_visible(scope_for(request.user, timezone.now()), company_id)
    company = ClientCompany.objects.filter(pk=company_id).first()
    stage = stage_by_number(number)
    if company is None or stage is None or stage not in MANUAL_STAGES:
        raise Http404
    return company, stage


def _journal(staff: StaffMember, company_id: UUID, number: int, old: Any, new: Any) -> None:
    with acting_as(staff):
        record(
            AuditAction.COMPANY_STAGE_CHANGED,
            company_id=company_id,
            object_type="company_stage",
            object_id=str(number),
            details={
                "stage": number,
                "from": old.isoformat() if old else None,
                "to": new.isoformat() if new else None,
            },
        )


def _application_date(company_id: UUID, stage: int) -> datetime | None:
    """Самое раннее поступление связанной заявки — нижняя граница этапа 1 (ADR-0015).

    Правило — по самим заявкам, а не по источнику отметки: после ручного переноса раньше
    отметка становится ручной, но заявка остаётся, и её дату нельзя потерять (ревью #116).
    """
    if stage != Stage.APPLICATION_SUBMITTED.value:
        return None
    first: datetime | None = Application.objects.filter(
        company_id=company_id, status=ApplicationStatus.LINKED.value
    ).aggregate(first=Min("received_at"))["first"]
    return first


class CompanyStageView(APIView):
    """Поставить, исправить или снять ручную отметку об этапе 1 или 2."""

    permission_classes = [CanMarkStages]

    @extend_schema(
        operation_id="company_stage_mark",
        summary="Отметить этап 1 или 2",
        description=(
            "Руководитель или аккаунт-менеджер компании. Дата не позже текущего момента; "
            "этап — 1 или 2. Дату этапа 1 по связанной заявке можно сдвинуть только раньше."
        ),
        tags=["funnel"],
        request=MarkSerializer,
        responses=MarkSchema,
    )
    def put(self, request: Request, company_id: UUID, number: int) -> Response:
        _, stage = _target(request, company_id, number)
        body = MarkSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        reached_at: datetime = body.validated_data["reachedAt"]
        if reached_at > timezone.now() + CLOCK_SKEW:
            raise ValidationError({"reachedAt": "Дата этапа не может быть в будущем"})
        assert isinstance(request.user, StaffMember)  # CanMarkStages
        with transaction.atomic():
            # Строка компании под блокировкой: два первых PUT одной отметки идут по очереди,
            # а не падают на уникальности (ревью #86).
            ClientCompany.objects.select_for_update(no_key=True).filter(pk=company_id).first()
            mark = CompanyStage.objects.filter(company_id=company_id, stage=stage).first()
            old = mark.reached_at if mark else None
            applied = _application_date(company_id, stage)
            if applied is not None and reached_at > applied:
                raise ValidationError(
                    {"reachedAt": "Этап 1 по заявке можно сдвинуть только раньше"}
                )
            if mark is not None and reached_at == old:
                return Response({"stage": number, "reachedAt": reached_at})  # ничего не меняется
            if mark is None:
                mark = CompanyStage(
                    company_id=company_id, stage=stage, source=CompanyStage.Source.MANUAL
                )
            mark.reached_at, mark.set_by = reached_at, request.user
            mark.source = CompanyStage.Source.MANUAL
            mark.save()
            _journal(request.user, company_id, number, old, reached_at)
        return Response({"stage": number, "reachedAt": reached_at})

    @extend_schema(
        operation_id="company_stage_unmark",
        summary="Снять отметку об этапе 1 или 2",
        tags=["funnel"],
        responses={204: None},
    )
    def delete(self, request: Request, company_id: UUID, number: int) -> Response:
        _, stage = _target(request, company_id, number)
        assert isinstance(request.user, StaffMember)  # CanMarkStages
        with transaction.atomic():
            # Тот же порядок, что у PUT и у связи заявки: компания, затем этап (#312).
            ClientCompany.objects.select_for_update(no_key=True).filter(pk=company_id).first()
            mark = (
                CompanyStage.objects.select_for_update()
                .filter(company_id=company_id, stage=stage)
                .exclude(source=CompanyStage.Source.EVENTS)
                .first()
            )
            if mark is None:
                raise Http404
            if _application_date(company_id, stage) is not None:
                raise ValidationError({"detail": "Этап 1 по заявке снять нельзя"})
            mark.delete()
            _journal(request.user, company_id, number, mark.reached_at, None)
        return Response(status=status.HTTP_204_NO_CONTENT)
