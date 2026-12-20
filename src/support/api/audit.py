"""Журнал доступа для аудитора ИБ: выгрузка, экран и проверка цепочки (ТЗ «Безопасность», ADR-0003)."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from django.http import HttpResponseBase, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import IsAuditor
from support.audit import LogState, acting_as, record, verify_log
from support.models import AuditAction, AuditEntry, StaffMember

COLUMNS = (
    "seq",
    "prev_hash",
    "hash",
    "occurred_at",
    "actor_id",
    "actor_role",
    "action",
    "company_id",
    "object_type",
    "object_id",
    "details",
)
# Табличные редакторы выполняют ячейку, начинающуюся с этих символов, как формулу.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: str) -> str:
    """Экранировать ячейку CSV, которую табличный редактор принял бы за формулу."""
    return "'" + value if value.startswith(FORMULA_PREFIXES) else value


def _aware(value: str, name: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise serializers.ValidationError({name: "Ожидается дата и время ISO 8601"}) from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise serializers.ValidationError({name: "Нужен часовой пояс, например +03:00 или Z"})
    return moment


# Решение Архитектора 20.12.2026 (#153): одна выгрузка CSV — не больше 366 дней.
MAX_CSV_PERIOD = timedelta(days=366)


class ExportPagination(LimitOffsetPagination):
    """Страница JSON-выгрузки: не больше 200 записей, как у экрана журнала (#153)."""

    max_limit = 200


class ExportQuery(serializers.Serializer[dict[str, Any]]):
    """Период ``[from, to)`` и формат выгрузки.

    Для JSON оба конца необязательны. Для CSV обязательны оба, и период не длиннее 366 дней.
    """

    output = serializers.ChoiceField(choices=["json", "csv"], default="json")

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        result: dict[str, Any] = dict(super().to_internal_value(data))
        for name in ("from", "to"):
            raw = data.get(name)
            result[name] = _aware(raw, name) if raw else None
        if result["from"] and result["to"] and result["from"] >= result["to"]:
            raise serializers.ValidationError({"to": "Конец периода должен быть позже начала"})
        if result.get("output") == "csv":
            if not (result["from"] and result["to"]):
                raise serializers.ValidationError(
                    {"from": "Для выгрузки CSV задайте начало и конец периода"}
                )
            if result["to"] - result["from"] > MAX_CSV_PERIOD:
                raise serializers.ValidationError(
                    {"to": "Период выгрузки CSV — не больше 366 дней"}
                )
        return result


class EntrySerializer(serializers.ModelSerializer[AuditEntry]):
    class Meta:
        model = AuditEntry
        fields: tuple[str, ...] = COLUMNS


def _chain(state: LogState) -> dict[str, Any]:
    return {
        "ok": state.ok,
        "entries": state.entries,
        "last_seq": state.last_seq,
        "last_hash": state.last_hash,
        "broken_seq": state.broken_seq,
        "reason": state.reason.value if state.reason else None,
    }


ChainSchema = inline_serializer(
    "AuditChainState",
    {
        "ok": serializers.BooleanField(),
        "entries": serializers.IntegerField(),
        "last_seq": serializers.IntegerField(allow_null=True),
        "last_hash": serializers.CharField(allow_null=True),
        "broken_seq": serializers.IntegerField(allow_null=True),
        "reason": serializers.CharField(allow_null=True),
    },
)
PageSchema = inline_serializer(
    "AuditEntriesPage",
    {
        "count": serializers.IntegerField(),
        "next": serializers.URLField(allow_null=True),
        "previous": serializers.URLField(allow_null=True),
        "results": EntrySerializer(many=True),
    },
)
_PERIOD_HELP = "ISO 8601 с часовым поясом; «+» в адресе кодируется как %2B. Период [from, to)."


class AuditEntriesView(APIView):
    """GET /api/v1/audit/entries/?from=&to=&output=json|csv — только аудитор ИБ."""

    permission_classes = [IsAuditor]

    @extend_schema(
        operation_id="audit_entries_export",
        summary="Выгрузить журнал доступа",
        description=(
            "Только для аудитора ИБ. Отдаёт записи журнала за период. JSON — страницами до 200 "
            "записей. CSV — за период не длиннее 366 дней, оба конца обязательны; итог проверки "
            "всей цепочки и последний хеш — в заголовках. Для JSON цепочку проверяет "
            "GET /api/v1/audit/chain/. Сама выгрузка пишется в журнал."
        ),
        tags=["audit"],
        parameters=[
            OpenApiParameter(
                "from", OpenApiTypes.DATETIME, description="Начало, включительно. " + _PERIOD_HELP
            ),
            OpenApiParameter(
                "to", OpenApiTypes.DATETIME, description="Конец, не включая. " + _PERIOD_HELP
            ),
            OpenApiParameter("output", str, enum=["json", "csv"], default="json"),
            OpenApiParameter("limit", int, description="Только для output=json, не больше 200"),
            OpenApiParameter("offset", int, description="Только для output=json"),
            OpenApiParameter(
                "X-Audit-Chain-Ok",
                str,
                OpenApiParameter.HEADER,
                response=[200],
                description="Только для CSV: цела ли цепочка (true/false)",
            ),
            OpenApiParameter(
                "X-Audit-Last-Hash",
                str,
                OpenApiParameter.HEADER,
                response=[200],
                description="Только для CSV: хеш последней записи журнала",
            ),
        ],
        responses={
            (200, "application/json"): PageSchema,
            (200, "text/csv"): OpenApiResponse(
                OpenApiTypes.STR,
                description="CSV, колонки как у записи; ячейки-формулы экранированы «'»",
            ),
            400: OpenApiResponse(
                description="Неверный период или формат; для CSV — нет конца периода или он "
                "длиннее 366 дней"
            ),
            401: OpenApiResponse(description="Нет аутентификации"),
            403: OpenApiResponse(description="Не аудитор ИБ или заблокирован"),
        },
    )
    def get(self, request: Request) -> HttpResponseBase:
        query = ExportQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        period = query.validated_data
        entries = AuditEntry.objects.order_by("seq")
        if period["from"]:
            entries = entries.filter(occurred_at__gte=period["from"])
        if period["to"]:
            entries = entries.filter(occurred_at__lt=period["to"])

        if period["output"] == "csv":
            # Полный проход журнала — только для CSV, не на каждой странице JSON (#153).
            return self._csv(request, entries, period, verify_log())
        paginator = ExportPagination()
        page = paginator.paginate_queryset(entries, request, view=self) or []
        self._log(request, period, rows=len(page), limit=paginator.limit, offset=paginator.offset)
        return paginator.get_paginated_response(EntrySerializer(page, many=True).data)

    def _csv(
        self,
        request: Request,
        entries: QuerySet[AuditEntry],
        period: dict[str, Any],
        state: LogState,
    ) -> StreamingHttpResponse:
        self._log(request, period, rows=entries.count(), limit=None, offset=None)

        def rows() -> Iterator[str]:
            buffer = _Line()
            writer = csv.writer(buffer)
            writer.writerow(COLUMNS)
            yield buffer.take()
            for entry in entries.iterator(chunk_size=2000):
                writer.writerow([csv_safe(_text(getattr(entry, c))) for c in COLUMNS])
                yield buffer.take()

        response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit-log.csv"'
        response["X-Audit-Chain-Ok"] = "true" if state.ok else "false"
        response["X-Audit-Last-Hash"] = state.last_hash or ""
        return response

    @staticmethod
    def _log(
        request: Request,
        period: dict[str, Any],
        *,
        rows: int,
        limit: int | None,
        offset: int | None,
    ) -> None:
        with acting_as(request.user):
            record(
                AuditAction.EXPORT,
                object_type="support.auditentry",
                details={
                    "from": period["from"].isoformat() if period["from"] else None,
                    "to": period["to"].isoformat() if period["to"] else None,
                    "output": period["output"],
                    "rows": rows,
                    "limit": limit,
                    "offset": offset,
                },
            )


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


class _Line:
    """Приёмник для csv.writer: отдаёт написанное построчно для потоковой выгрузки."""

    def __init__(self) -> None:
        self._parts: list[str] = []

    def write(self, text: str) -> None:
        self._parts.append(text)

    def take(self) -> str:
        line, self._parts = "".join(self._parts), []
        return line


# --- Экран аудитора (#136): просмотр с фильтрами и проверка цепочки по кнопке ---

SYSTEM_ACTOR = "system"
VIEW_LIMIT = 50
VIEW_MAX = 200


class ViewQuery(ExportQuery):
    """Период как у выгрузки; действие, сотрудник (или «system»), компания; страница."""

    output = None  # type: ignore[assignment]
    action = serializers.ChoiceField(choices=AuditAction.choices, required=False)
    actor = serializers.CharField(required=False)
    company = serializers.UUIDField(required=False)
    limit = serializers.IntegerField(min_value=1, max_value=VIEW_MAX, default=VIEW_LIMIT)
    offset = serializers.IntegerField(min_value=0, default=0)

    def validate_actor(self, value: str) -> str:
        if value == SYSTEM_ACTOR:
            return value
        try:
            return str(UUID(value))
        except ValueError:
            raise serializers.ValidationError("Сотрудник — UUID или «system»") from None


class ViewRowSerializer(EntrySerializer):
    """Запись и подписи: что за действие и кто. Названий компаний нет: аудитор не видит
    данных компаний (ADR-0002), в названии ИП бывает ФИО (#120)."""

    actionLabel = serializers.SerializerMethodField()
    actorName = serializers.SerializerMethodField()

    class Meta(EntrySerializer.Meta):
        fields: tuple[str, ...] = (*COLUMNS, "actionLabel", "actorName")

    def get_actionLabel(self, entry: AuditEntry) -> str:
        return str(AuditAction(entry.action).label)

    def get_actorName(self, entry: AuditEntry) -> str:
        if entry.actor_id is None:
            return "Система"
        names: dict[UUID, str] = self.context["names"]
        return names.get(entry.actor_id, str(entry.actor_id))


def _period_filter(entries: QuerySet[AuditEntry], query: dict[str, Any]) -> QuerySet[AuditEntry]:
    if query["from"]:
        entries = entries.filter(occurred_at__gte=query["from"])
    if query["to"]:
        entries = entries.filter(occurred_at__lt=query["to"])
    return entries


class AuditViewView(APIView):
    """GET /api/v1/audit/view/ — страница журнала для экрана аудитора, новые сверху."""

    permission_classes = [IsAuditor]

    @extend_schema(
        operation_id="audit_view",
        summary="Журнал доступа на экране",
        description=(
            "Только для аудитора ИБ. Фильтры: период [from, to), действие, сотрудник "
            "(UUID или system), компания. Цепочку не проверяет — для этого audit/chain/. "
            "Просмотр пишется в журнал (audit_viewed)."
        ),
        tags=["audit"],
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATETIME, description=_PERIOD_HELP),
            OpenApiParameter("to", OpenApiTypes.DATETIME, description=_PERIOD_HELP),
            OpenApiParameter("action", str, enum=[a.value for a in AuditAction]),
            OpenApiParameter("actor", str, description="UUID сотрудника или system"),
            OpenApiParameter("company", OpenApiTypes.UUID),
            OpenApiParameter("limit", int, description=f"По умолчанию {VIEW_LIMIT}, до {VIEW_MAX}"),
            OpenApiParameter("offset", int),
        ],
        responses=inline_serializer(
            "AuditViewPage",
            {
                "count": serializers.IntegerField(),
                "results": ViewRowSerializer(many=True),
                "actions": inline_serializer(
                    "AuditActionOption",
                    {"value": serializers.CharField(), "label": serializers.CharField()},
                    many=True,
                ),
            },
        ),
    )
    def get(self, request: Request) -> Response:
        query = ViewQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        entries = _period_filter(AuditEntry.objects.all(), data)
        if "action" in data:
            entries = entries.filter(action=data["action"])
        if "actor" in data:
            actor = data["actor"]
            entries = entries.filter(actor_id=None if actor == SYSTEM_ACTOR else actor)
        if "company" in data:
            entries = entries.filter(company_id=data["company"])
        count = entries.count()
        start, limit = data["offset"], data["limit"]
        page = list(entries.order_by("-seq")[start : start + limit])
        actors = {e.actor_id for e in page if e.actor_id is not None}
        names = dict(StaffMember.objects.filter(pk__in=actors).values_list("pk", "full_name"))
        rows = ViewRowSerializer(page, many=True, context={"names": names}).data
        with acting_as(request.user):
            record(
                AuditAction.AUDIT_VIEWED,
                object_type="support.auditentry",
                details={
                    "view": "entries",
                    "from": data["from"].isoformat() if data["from"] else None,
                    "to": data["to"].isoformat() if data["to"] else None,
                    "action": data.get("action"),
                    "actor": data.get("actor"),
                    "company": str(data["company"]) if "company" in data else None,
                    "limit": limit,
                    "offset": start,
                    "rows": len(page),
                },
            )
        actions = [{"value": a.value, "label": str(a.label)} for a in AuditAction]
        return Response({"count": count, "results": rows, "actions": actions})


class AuditChainView(APIView):
    """GET /api/v1/audit/chain/ — проверить цепочку целиком, по кнопке на экране."""

    permission_classes = [IsAuditor]

    @extend_schema(
        operation_id="audit_chain",
        summary="Проверить цепочку журнала",
        description=(
            "Только для аудитора ИБ. Полный проход по журналу. Проверка пишется в журнал "
            "(audit_viewed, view=chain) после подсчёта: итог не включает эту запись."
        ),
        tags=["audit"],
        responses=ChainSchema,
    )
    def get(self, request: Request) -> Response:
        state = verify_log()
        with acting_as(request.user):
            record(
                AuditAction.AUDIT_VIEWED,
                object_type="support.auditentry",
                details={
                    "view": "chain",
                    "result": "ok" if state.ok else "broken",
                    "entries": state.entries,
                },
            )
        return Response(_chain(state))
