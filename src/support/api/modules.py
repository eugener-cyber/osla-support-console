"""Модули консоли: просмотр и выключатель для администратора (#193, ADR-0018).

Просмотр не журналируется: это настройка, а не данные клиентов. Изменение пишет в журнал
``support.modules.toggle`` (``module_toggled``, старое и новое значение).
"""

from __future__ import annotations

from typing import Any

from django.http import Http404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import IsAdmin
from support.models import ConsoleModule, ModuleKey, StaffMember
from support.modules import toggle


class ModuleAuthorSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    fullName = serializers.CharField()


class ModuleSchema(serializers.Serializer[Any]):
    key = serializers.ChoiceField(choices=ModuleKey.choices)
    name = serializers.CharField()
    enabled = serializers.BooleanField()
    changedAt = serializers.DateTimeField(allow_null=True)
    changedBy = ModuleAuthorSchema(allow_null=True)


class ToggleSerializer(serializers.Serializer[dict[str, Any]]):
    enabled = serializers.BooleanField()


def _body(key: ModuleKey, module: ConsoleModule | None) -> dict[str, Any]:
    author = module.changed_by if module else None
    return {
        "key": key.value,
        "name": key.label,
        "enabled": bool(module and module.enabled),
        "changedAt": module.changed_at if module else None,
        "changedBy": {"id": str(author.pk), "fullName": author.full_name} if author else None,
    }


class ModuleListView(APIView):
    """GET /api/v1/modules/ — администратор."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="modules_list",
        summary="Модули SupDesk",
        description="Администратор. Модули с выключателем и кто менял их последним.",
        tags=["admin"],
        responses=ModuleSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        stored = {m.key: m for m in ConsoleModule.objects.select_related("changed_by")}
        return Response([_body(key, stored.get(key.value)) for key in ModuleKey])


class ModuleView(APIView):
    """PUT /api/v1/modules/<key>/ — администратор включает или выключает модуль."""

    permission_classes = [IsAdmin]

    @extend_schema(
        operation_id="modules_toggle",
        summary="Включить или выключить модуль",
        description=(
            "Администратор. Изменение пишется в журнал со старым и новым значением; то же "
            "значение — ответ без новой записи."
        ),
        tags=["admin"],
        request=ToggleSerializer,
        responses={
            200: ModuleSchema,
            403: OpenApiResponse(description="Не администратор"),
            404: OpenApiResponse(description="Нет такого модуля"),
        },
    )
    def put(self, request: Request, key: str) -> Response:
        if key not in ModuleKey.values:
            raise Http404
        body = ToggleSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        assert isinstance(request.user, StaffMember)  # IsAdmin
        module = toggle(request.user, ModuleKey(key), body.validated_data["enabled"])
        return Response(_body(ModuleKey(key), module))
