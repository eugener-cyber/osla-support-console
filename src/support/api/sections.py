"""Справочник разделов продукта (#224): читают сотрудники, правит администратор.

Раздел не удаляется — скрывается (``active``); код после создания не меняется. Каждая правка
пишется в журнал доступа самой моделью (``JournaledModel``).
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import IsActiveStaff, IsAdmin
from support.audit import acting_as
from support.models import ProductSection


class CanEditSections(IsAdmin):
    message = "Справочник разделов правит администратор"


class SectionSerializer(serializers.Serializer[ProductSection]):
    code = serializers.SlugField(max_length=32)
    name = serializers.CharField(max_length=100)
    position = serializers.IntegerField(min_value=0, max_value=32767, default=0)
    active = serializers.BooleanField(default=True)


class SectionChangeSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=100, required=False)
    position = serializers.IntegerField(min_value=0, max_value=32767, required=False)
    active = serializers.BooleanField(required=False)


def _write(request: Request) -> bool:
    return request.method not in ("GET", "HEAD", "OPTIONS")


def _save(request: Request, section: ProductSection) -> None:
    try:
        with transaction.atomic(), acting_as(request.user):
            section.save()
    except ModelValidationError as error:
        raise ValidationError(error.message_dict) from None
    except IntegrityError:  # гонка двух одинаковых правок: проверка модели уже прошла
        raise ValidationError({"name": "Раздел с таким кодом или названием уже есть"}) from None


class SectionsView(APIView):
    """GET и POST /api/v1/product-sections/ — список разделов и новый раздел."""

    # Только JSON: из формы отсутствующий флаг читается как «ложь» и скрыл бы раздел.
    parser_classes = [JSONParser]

    def get_permissions(self) -> list[Any]:
        return [CanEditSections()] if _write(self.request) else [IsActiveStaff()]

    @extend_schema(
        operation_id="sections_list",
        summary="Разделы продукта",
        tags=["tickets"],
        responses=SectionSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = ProductSection.objects.all()
        return Response(SectionSerializer(rows, many=True).data)  # type: ignore[arg-type]

    @extend_schema(
        operation_id="sections_create",
        summary="Новый раздел продукта",
        tags=["tickets"],
        request=SectionSerializer,
        responses={201: SectionSerializer},
    )
    def post(self, request: Request) -> Response:
        body = SectionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        if ProductSection.objects.filter(code=body.validated_data["code"]).exists():
            raise ValidationError({"code": "Раздел с таким кодом уже есть"})
        section = ProductSection(**body.validated_data)
        _save(request, section)
        return Response(SectionSerializer(section).data, status=status.HTTP_201_CREATED)


class SectionView(APIView):
    """PATCH /api/v1/product-sections/{code}/ — название, порядок, скрыть или вернуть."""

    permission_classes = [CanEditSections]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="sections_update",
        summary="Изменить раздел продукта",
        tags=["tickets"],
        request=SectionChangeSerializer,
        responses=SectionSerializer,
    )
    def patch(self, request: Request, code: str) -> Response:
        section = get_object_or_404(ProductSection, code=code)
        body = SectionChangeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        for field, value in body.validated_data.items():
            setattr(section, field, value)
        _save(request, section)
        return Response(SectionSerializer(section).data)
