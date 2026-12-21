"""API базы знаний: список и статья, только чтение (ADR-0017).

Права по умолчанию — любой активный сотрудник. Чтение в журнал не пишется: в статьях нет
персональных данных. Поиск — по заголовку, пути, ключевым словам и вопросам, не по тексту.
"""

from __future__ import annotations

from typing import Any

from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.kb import ID, QUERY_MAX, normalize
from support.models import KbArticle


class KbListItemSerializer(serializers.Serializer[KbArticle]):
    id = serializers.CharField()
    title = serializers.CharField()
    type = serializers.CharField()
    module = serializers.CharField()
    path = serializers.CharField()
    flagged = serializers.SerializerMethodField()

    def get_flagged(self, article: KbArticle) -> bool:
        return bool(article.review_flags)


class KbRelatedSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    title = serializers.CharField()


class KbArticleSerializer(KbListItemSerializer):
    roles = serializers.ListField(child=serializers.CharField())
    keywords = serializers.ListField(child=serializers.CharField())
    questions = serializers.ListField(child=serializers.CharField())
    reviewFlags = serializers.ListField(child=serializers.CharField(), source="review_flags")
    body = serializers.CharField()
    related = serializers.SerializerMethodField()

    def get_related(self, article: KbArticle) -> list[dict[str, str]]:
        # Только существующие и не сама статья, в порядке пакета.
        wanted = [item for item in article.related if item != article.id]
        titles = dict(KbArticle.objects.filter(id__in=wanted).values_list("id", "title"))
        return [
            {"id": item, "title": titles[item]} for item in dict.fromkeys(wanted) if item in titles
        ]


class KbListView(APIView):
    """GET /api/v1/kb/ — статьи без текста, по номеру; без страниц: пакет — сотни статей."""

    @extend_schema(
        operation_id="kb_list",
        summary="Статьи базы знаний",
        tags=["kb"],
        parameters=[
            OpenApiParameter("query", str, required=False, description="Заголовок, путь, вопросы"),
            OpenApiParameter("module", str, required=False),
        ],
        responses=KbListItemSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        articles = KbArticle.objects.order_by("number")
        query = normalize(request.query_params.get("query", "").strip()[:QUERY_MAX])
        if query:
            articles = articles.filter(search_text__contains=query)
        module = request.query_params.get("module", "").strip()
        if module:
            articles = articles.filter(module=module)
        return Response(KbListItemSerializer(articles, many=True).data)  # type: ignore[arg-type]


class KbArticleView(APIView):
    """GET /api/v1/kb/<id>/ — статья целиком."""

    @extend_schema(
        operation_id="kb_article",
        summary="Статья базы знаний",
        tags=["kb"],
        responses=KbArticleSerializer,
    )
    def get(self, request: Request, article_id: str) -> Response:
        # Номер не по шаблону — 404 без запроса к базе.
        article = (
            KbArticle.objects.filter(id=article_id).first() if ID.fullmatch(article_id) else None
        )
        if article is None:
            raise Http404
        return Response(KbArticleSerializer(article).data)
