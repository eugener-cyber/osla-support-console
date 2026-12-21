"""API замечаний сотрудников о консоли (#172, ADR-0016).

Работает, только если включён ``FEEDBACK_ENABLED``: иначе каждый маршрут отвечает 404 — после
проверки прав, чтобы вне сети и без сессии ответ был прежним. Чужое замечание отвечает так же,
как несуществующее. Открытие снимка пишется в журнал доступа: на нём могут быть данные клиентов.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db.models import Count, QuerySet
from django.http import Http404, HttpResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from support import feedback as ops
from support.api.throttles import _SettingsRate
from support.audit import acting_as, record
from support.models import (
    AuditAction,
    Feedback,
    FeedbackKind,
    FeedbackPriority,
    FeedbackStatus,
    StaffMember,
)

LIST_LIMIT = 200
_RATE = re.compile(r"^(\d+)/(\d*)([smhd])")
_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


class FeedbackThrottle(_SettingsRate):
    """Новые замечания — 10 за 10 минут на сотрудника; порог вида «10/10m»."""

    scope = "feedback"

    def parse_rate(self, rate: str | None) -> tuple[int | None, int | None]:
        found = _RATE.match(rate or "")
        if found is None:  # pragma: no cover - порог задан в настройках
            return None, None
        count, many, unit = found.groups()
        return int(count), int(many or 1) * _SECONDS[unit]

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


def _person(staff: StaffMember) -> dict[str, str]:
    return {"id": str(staff.id), "fullName": staff.full_name}


def _item(item: Feedback) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "number": item.number,
        "kind": item.kind,
        "status": item.status,
        "priority": item.priority,
        "text": item.text,
        "author": _person(item.author),
        "route": item.route,
        "hasScreenshot": item.has_screenshot,
        "createdAt": item.created_at,
        "updatedAt": item.updated_at,
    }


def _card(item: Feedback, staff: StaffMember) -> dict[str, Any]:
    events = item.events.select_related("staff")
    return _item(item) | {
        "note": item.note,
        "appVersion": item.app_version,
        "platform": item.platform,
        "clientLog": item.client_log,
        "events": [
            {
                "kind": e.kind,
                "at": e.created_at,
                "staff": _person(e.staff),
                "from": e.old or None,
                "to": e.new or None,
                "text": e.text or None,
            }
            for e in events
        ],
        "manage": ops.manages(staff),
        "mine": item.author_id == staff.pk,
    }


def _staff(request: Request) -> StaffMember:
    staff = request.user
    assert isinstance(staff, StaffMember)  # IsActiveStaff по умолчанию
    return staff


def _visible(request: Request) -> QuerySet[Feedback]:
    return Feedback.objects.filter(ops.visible(_staff(request))).select_related("author")


def _visible_item(request: Request, feedback_id: UUID) -> Feedback:
    item = _visible(request).filter(pk=feedback_id).first()
    if item is None:
        raise Http404
    return item


def _invalid(error: ops.FeedbackError) -> ValidationError:
    return ValidationError({error.field: [error.message]})


class _FeedbackView(APIView):
    """Общее: модуль выключен — 404 после проверки прав."""

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if not settings.FEEDBACK_ENABLED:
            raise Http404


class FeedbackItemSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    kind = serializers.ChoiceField(FeedbackKind.values)
    status = serializers.ChoiceField(FeedbackStatus.values)
    priority = serializers.ChoiceField(FeedbackPriority.values)
    text = serializers.CharField()
    author = serializers.DictField(help_text="id, fullName")
    route = serializers.CharField(help_text="Шаблон пути экрана, без номеров")
    hasScreenshot = serializers.BooleanField()
    createdAt = serializers.DateTimeField()
    updatedAt = serializers.DateTimeField()


class FeedbackListSchema(serializers.Serializer[Any]):
    items = FeedbackItemSchema(many=True)
    total = serializers.IntegerField()
    counts = serializers.DictField(child=serializers.IntegerField(), help_text="По статусам")
    manage = serializers.BooleanField(help_text="Сотрудник разбирает все замечания")


class FeedbackCardSchema(FeedbackItemSchema):
    note = serializers.CharField()
    appVersion = serializers.CharField()
    platform = serializers.CharField()
    clientLog = serializers.CharField()
    events = serializers.ListField(child=serializers.DictField())
    manage = serializers.BooleanField()
    mine = serializers.BooleanField()


class FeedbackCreateSerializer(serializers.Serializer[Any]):
    kind = serializers.CharField()
    text = serializers.CharField(trim_whitespace=False)
    route = serializers.CharField(required=False, allow_blank=True, default="")
    appVersion = serializers.CharField(required=False, allow_blank=True, default="")
    platform = serializers.CharField(required=False, allow_blank=True, default="")
    clientLog = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=False
    )
    screenshot = serializers.FileField(required=False, help_text="JPEG или PNG до 900 КБ")


class FeedbackChangeSerializer(serializers.Serializer[Any]):
    status = serializers.CharField(required=False)
    priority = serializers.CharField(required=False)
    note = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    comment = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)


class FeedbackCommentSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(trim_whitespace=False)


class FeedbackAttentionSchema(serializers.Serializer[Any]):
    items = serializers.ListField(
        child=serializers.DictField(), help_text="id, number, kind: fixed | question | new, text"
    )
    badge = serializers.IntegerField()


class FeedbackListView(_FeedbackView):
    """GET — замечания, видимые сотруднику; POST — новое замечание (multipart)."""

    parser_classes = [MultiPartParser]

    def get_throttles(self) -> list[BaseThrottle]:
        return [FeedbackThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        operation_id="feedback_list",
        summary="Замечания о консоли",
        description="Разбирающему — все, остальным — свои. Новые первыми, не больше 200.",
        tags=["feedback"],
        parameters=[
            OpenApiParameter("status", str, required=False, description="Статус"),
            OpenApiParameter("kind", str, required=False, description="Вид"),
        ],
        responses=FeedbackListSchema,
    )
    def get(self, request: Request) -> Response:
        items = _visible(request)
        counts = {s: 0 for s in FeedbackStatus.values} | {
            row["status"]: row["n"]
            for row in items.order_by().values("status").annotate(n=Count("id"))
        }
        wanted, kind = request.query_params.get("status"), request.query_params.get("kind")
        if wanted:
            if wanted not in FeedbackStatus.values:
                raise ValidationError({"status": ["Неизвестный статус"]})
            items = items.filter(status=wanted)
        if kind:
            if kind not in FeedbackKind.values:
                raise ValidationError({"kind": ["Неизвестный вид"]})
            items = items.filter(kind=kind)
        return Response(
            {
                "items": [_item(item) for item in items[:LIST_LIMIT]],
                "total": items.count(),
                "counts": counts,
                "manage": ops.manages(_staff(request)),
            }
        )

    @extend_schema(
        operation_id="feedback_create",
        summary="Сообщить о находке",
        description="Снимок проверяется по сигнатуре файла, журнал браузера очищается заново.",
        tags=["feedback"],
        request={"multipart/form-data": FeedbackCreateSerializer},
        responses={201: FeedbackCardSchema},
    )
    def post(self, request: Request) -> Response:
        form = FeedbackCreateSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        upload = data.get("screenshot")
        if upload is not None and upload.size > ops.SCREENSHOT_MAX:
            raise ValidationError({"screenshot": ["Снимок слишком большой — отправьте без снимка"]})
        draft = ops.Draft(
            kind=data["kind"],
            text=data["text"],
            route=data["route"],
            app_version=data["appVersion"],
            platform=data["platform"],
            client_log=data["clientLog"],
            screenshot=None if upload is None else upload.read(),
        )
        staff = _staff(request)
        try:
            with acting_as(staff):
                item = ops.create(staff, draft)
        except ops.FeedbackError as error:
            raise _invalid(error) from error
        return Response(_card(item, staff), status=status.HTTP_201_CREATED)


class FeedbackView(_FeedbackView):
    """GET — карточка замечания; PATCH — статус, приоритет, заметка, комментарий."""

    parser_classes = [JSONParser]

    @extend_schema(operation_id="feedback_get", summary="Замечание", tags=["feedback"],
                   responses=FeedbackCardSchema)  # fmt: skip
    def get(self, request: Request, feedback_id: UUID) -> Response:
        return Response(_card(_visible_item(request, feedback_id), _staff(request)))

    @extend_schema(
        operation_id="feedback_change",
        summary="Изменить замечание",
        description="Статус и приоритет меняет разбирающий. Автор только принимает «Исправлено» "
        "(done) или возвращает в работу (work) с комментарием.",
        tags=["feedback"],
        request=FeedbackChangeSerializer,
        responses=FeedbackCardSchema,
    )
    def patch(self, request: Request, feedback_id: UUID) -> Response:
        item = _visible_item(request, feedback_id)
        form = FeedbackChangeSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        patch = ops.Change(
            status=data.get("status"),
            priority=data.get("priority"),
            note=data.get("note"),
            comment=data.get("comment"),
        )
        staff = _staff(request)
        try:
            with acting_as(staff):
                ops.change(staff, item, patch)
        except ops.NotAllowedError as error:
            raise PermissionDenied(error.message) from error
        except ops.FeedbackError as error:
            raise _invalid(error) from error
        return Response(_card(item, staff))


class FeedbackCommentsView(_FeedbackView):
    """POST — комментарий в переписку замечания."""

    parser_classes = [JSONParser]

    @extend_schema(operation_id="feedback_comment", summary="Комментарий к замечанию",
                   tags=["feedback"], request=FeedbackCommentSerializer,
                   responses={201: FeedbackCardSchema})  # fmt: skip
    def post(self, request: Request, feedback_id: UUID) -> Response:
        item = _visible_item(request, feedback_id)
        form = FeedbackCommentSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        text = form.validated_data["text"]
        if not text.strip():
            raise ValidationError({"text": ["Напишите комментарий"]})
        staff = _staff(request)
        try:
            with acting_as(staff):
                ops.change(staff, item, ops.Change(comment=text))
        except ops.FeedbackError as error:
            raise _invalid(error) from error
        return Response(_card(item, staff), status=status.HTTP_201_CREATED)


class FeedbackScreenshotView(_FeedbackView):
    """GET — снимок экрана замечания. Открытие пишется в журнал доступа."""

    @extend_schema(
        operation_id="feedback_screenshot",
        summary="Снимок экрана замечания",
        tags=["feedback"],
        responses={(200, "image/*"): OpenApiResponse(description="JPEG или PNG")},
    )
    def get(self, request: Request, feedback_id: UUID) -> HttpResponse:
        item = _visible_item(request, feedback_id)
        shot = getattr(item, "screenshot", None) if item.has_screenshot else None
        if shot is None:
            raise Http404
        with acting_as(_staff(request)):
            record(AuditAction.FEEDBACK_VIEWED, object_type="support.feedback",
                   object_id=str(item.id), details={"number": item.number})  # fmt: skip
        response = HttpResponse(bytes(shot.data), content_type=shot.content_type)
        # Снимок — только картинка: даже подложенный под неё документ браузер не исполнит.
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        response["Content-Disposition"] = "inline"
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response


class FeedbackAttentionView(_FeedbackView):
    """GET — что ждёт сотрудника: счётчик для меню."""

    @extend_schema(operation_id="feedback_attention", summary="Замечания, ждущие внимания",
                   tags=["feedback"], responses=FeedbackAttentionSchema)  # fmt: skip
    def get(self, request: Request) -> Response:
        found = ops.attention(_staff(request))
        items = [
            {"id": str(item.id), "number": item.number, "kind": why, "text": item.text[:140]}
            for item, why in found
        ]
        return Response({"items": items, "badge": len(items)})
