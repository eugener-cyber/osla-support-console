"""Макросы: список, правка, архив, история и возврат версии (#331, ADR-0026).

Правила — в ``support.macros``; здесь формат запросов и ответов. Изменения пишет в журнал модель
(``macro_changed``). Просмотр не журналируется: данных клиентов в макросах быть не должно.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import IsMacroLead, IsMacroStaff
from support.api.tickets import MAX_TEXT
from support.macros import (
    MacroConflictError,
    MacroFields,
    MacroNotFoundError,
    MacroRuleError,
    can_edit,
    create_macro,
    edit_macro,
    restore_macro,
    set_macro_archived,
    shared_versions,
    visible_macros,
)
from support.models import Macro, MacroOp, MacroVersion, StaffMember
from support.work_hours import NotAllowedError

HINT = "Без имён, контактов и названий компаний: общий макрос видят все, история не стирается"


class MacroStaffSerializer(serializers.Serializer[StaffMember]):
    id = serializers.UUIDField()
    fullName = serializers.CharField(source="full_name")


class MacroSerializer(serializers.Serializer[Macro]):
    id = serializers.UUIDField()
    title = serializers.CharField()
    category = serializers.CharField()
    text = serializers.CharField()
    shared = serializers.BooleanField()
    archived = serializers.BooleanField()
    version = serializers.IntegerField()
    author = MacroStaffSerializer()
    updatedAt = serializers.DateTimeField(source="updated_at")
    canEdit = serializers.SerializerMethodField()

    def get_canEdit(self, macro: Macro) -> bool:
        return can_edit(macro, self.context["staff"])


class MacroVersionSerializer(serializers.Serializer[MacroVersion]):
    version = serializers.IntegerField()
    op = serializers.ChoiceField(choices=MacroOp.choices)
    restoredFrom = serializers.IntegerField(source="restored_from", allow_null=True)
    title = serializers.CharField()
    category = serializers.CharField()
    text = serializers.CharField()
    archived = serializers.BooleanField()
    changedAt = serializers.DateTimeField(source="changed_at")
    changedBy = MacroStaffSerializer(source="changed_by")


class MacroCreateSerializer(serializers.Serializer[Any]):
    title = serializers.CharField(max_length=200, help_text=HINT)
    category = serializers.CharField(max_length=60, required=False, default="", allow_blank=True)
    text = serializers.CharField(max_length=MAX_TEXT, help_text=HINT)
    shared = serializers.BooleanField()


class MacroVersionedSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, help_text="Версия, которую видел сотрудник")


class MacroEditSerializer(MacroCreateSerializer, MacroVersionedSerializer):
    pass


class MacroArchiveSerializer(MacroVersionedSerializer):
    archived = serializers.BooleanField()


class MacroRestoreSerializer(MacroVersionedSerializer):
    to = serializers.IntegerField(min_value=1, help_text="Какую версию вернуть")


class MacroConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


CHANGE_RESPONSES = {
    200: MacroSerializer,
    400: OpenApiResponse(description="Неверные данные или нарушено правило"),
    403: OpenApiResponse(description="Нет права менять макрос"),
    404: OpenApiResponse(description="Макроса нет или это чужой личный макрос"),
    409: OpenApiResponse(description="Макрос изменили после того, как его открыли"),
}


def _valid(serializer: serializers.Serializer[Any]) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    data: dict[str, Any] = serializer.validated_data
    return data


def _fields(data: dict[str, Any]) -> MacroFields:
    return MacroFields(data["title"], data["category"], data["text"], data["shared"])


class MacroView(APIView):
    permission_classes = [IsMacroStaff]

    def staff(self) -> StaffMember:
        assert isinstance(self.request.user, StaffMember)  # IsMacroStaff, IsMacroLead
        return self.request.user

    def body(self, macros: Any, many: bool = False) -> Any:
        return MacroSerializer(macros, many=many, context={"staff": self.staff()}).data

    def change(self, action: Callable[[], Macro], code: int = status.HTTP_200_OK) -> Response:
        try:
            macro = action()
        except MacroNotFoundError:
            raise Http404 from None
        except NotAllowedError as error:
            raise PermissionDenied(str(error)) from None
        except MacroConflictError as error:
            raise MacroConflict(str(error)) from None
        except MacroRuleError as error:
            raise ValidationError({"detail": str(error)}) from None
        return Response(self.body(macro), status=code)


class MacroListView(MacroView):
    """GET/POST /api/v1/macros/."""

    @extend_schema(
        operation_id="macros_list",
        summary="Макросы",
        description="Общие и свои личные, вместе с архивными. Поиск и отбор — на экране.",
        tags=["macros"],
        responses=MacroSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        # shortcut: без страниц, вместе с текстом; при тысячах макросов — поиск на сервере.
        macros = visible_macros(self.staff()).select_related("author").order_by("title", "id")
        return Response(self.body(macros, many=True))

    @extend_schema(
        operation_id="macro_create",
        summary="Создать макрос",
        tags=["macros"],
        request=MacroCreateSerializer,
        responses={
            201: MacroSerializer,
            400: OpenApiResponse(description="Неверные данные"),
            403: OpenApiResponse(description="Роль не пользуется макросами"),
        },
    )
    def post(self, request: Request) -> Response:
        fields = _fields(_valid(MacroCreateSerializer(data=request.data)))
        return self.change(lambda: create_macro(self.staff(), fields), status.HTTP_201_CREATED)


class MacroDetailView(MacroView):
    """PUT /api/v1/macros/<id>/."""

    @extend_schema(
        operation_id="macro_edit",
        summary="Изменить макрос",
        description=(
            "Общий меняют автор и руководитель, личный — только автор. Личный можно сделать "
            "общим, общий личным — нельзя. Те же данные — ответ без новой версии."
        ),
        tags=["macros"],
        request=MacroEditSerializer,
        responses=CHANGE_RESPONSES,
    )
    def put(self, request: Request, macro_id: UUID) -> Response:
        data = _valid(MacroEditSerializer(data=request.data))
        return self.change(
            lambda: edit_macro(self.staff(), macro_id, _fields(data), data["version"])
        )


class MacroArchiveView(MacroView):
    """POST /api/v1/macros/<id>/archive/."""

    @extend_schema(
        operation_id="macro_archive",
        summary="Убрать макрос в архив или вернуть",
        tags=["macros"],
        request=MacroArchiveSerializer,
        responses=CHANGE_RESPONSES,
    )
    def post(self, request: Request, macro_id: UUID) -> Response:
        data = _valid(MacroArchiveSerializer(data=request.data))
        return self.change(
            lambda: set_macro_archived(self.staff(), macro_id, data["archived"], data["version"])
        )


class MacroHistoryView(MacroView):
    """GET /api/v1/macros/<id>/history/ — руководитель."""

    permission_classes = [IsMacroLead]

    @extend_schema(
        operation_id="macro_history",
        summary="История макроса",
        description="Руководитель. Версии с того момента, как макрос стал общим, новые сверху.",
        tags=["macros"],
        responses={
            200: MacroVersionSerializer(many=True),
            403: OpenApiResponse(description="Не руководитель"),
            404: OpenApiResponse(description="Макроса нет или это чужой личный макрос"),
        },
    )
    def get(self, request: Request, macro_id: UUID) -> Response:
        macro = get_object_or_404(visible_macros(self.staff()), pk=macro_id)
        versions: Any = shared_versions(macro)
        return Response(MacroVersionSerializer(versions, many=True).data)


class MacroRestoreView(MacroView):
    """POST /api/v1/macros/<id>/restore/ — руководитель."""

    permission_classes = [IsMacroLead]

    @extend_schema(
        operation_id="macro_restore",
        summary="Вернуть прежнюю версию макроса",
        description=(
            "Руководитель. Возвращает название, категорию и текст новой версией: история не "
            "стирается. Общий макрос остаётся общим, архивный сначала возвращают из архива."
        ),
        tags=["macros"],
        request=MacroRestoreSerializer,
        responses=CHANGE_RESPONSES,
    )
    def post(self, request: Request, macro_id: UUID) -> Response:
        data = _valid(MacroRestoreSerializer(data=request.data))
        return self.change(
            lambda: restore_macro(self.staff(), macro_id, data["to"], data["version"])
        )
