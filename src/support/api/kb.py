"""API базы знаний: список и статья, только чтение (ADR-0017).

Права по умолчанию — любой активный сотрудник. Чтение в журнал не пишется: в статьях нет
персональных данных. Поиск — по заголовку, пути, ключевым словам и вопросам, не по тексту.
"""

from __future__ import annotations

from typing import Any

from django.http import Http404, HttpResponse
from django.utils.http import parse_etags
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.negotiation import BaseContentNegotiation
from rest_framework.parsers import BaseParser
from rest_framework.renderers import BaseRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.kb import QUERY_MAX, article_id_valid, normalize, visible_articles
from support.kb_images import IMAGE_NAME
from support.models import KbArticle, KbImage, KbSource


class KbListItemSerializer(serializers.Serializer[KbArticle]):
    id = serializers.CharField()
    title = serializers.CharField()
    type = serializers.CharField()
    module = serializers.CharField()
    path = serializers.CharField()
    category = serializers.CharField(help_text="Категория справочного центра; у пакета пусто")
    tags = serializers.ListField(child=serializers.CharField(), help_text="Теги справочного центра")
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
    replacedFrom = serializers.SerializerMethodField(
        help_text="Номер статьи-дубля, по адресу которой открыта эта (#290); иначе null"
    )

    def get_replacedFrom(self, article: KbArticle) -> str | None:
        replaced_from: str | None = self.context.get("replaced_from")
        return replaced_from

    def get_related(self, article: KbArticle) -> list[dict[str, str]]:
        # Только видимые и не сама статья, в порядке источника: связь на ещё не пришедшую или
        # скрытую статью хранится и появится, когда статья станет видна (#255). Связь на
        # заменённую статью ведёт на основную, без повторов (#290).
        mains = dict(
            KbArticle.objects.filter(source=KbSource.PACKAGE, id__in=article.related)
            .exclude(replaced_by="")
            .values_list("id", "replaced_by")
        )
        wanted = [mains.get(item, item) for item in article.related]
        wanted = [item for item in dict.fromkeys(wanted) if item != article.id]
        titles = dict(visible_articles().filter(id__in=wanted).values_list("id", "title"))
        return [{"id": item, "title": titles[item]} for item in wanted if item in titles]


class KbListView(APIView):
    """GET /api/v1/kb/ — видимые статьи без текста, в порядке источника; без страниц: сотни."""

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
        articles = visible_articles()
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
        if not article_id_valid(article_id):
            raise Http404
        article = visible_articles().filter(id=article_id).first()
        replaced_from = None
        if article is None:
            # Адрес дубля открывает основную статью (#290): ссылки в ответах не ломаются.
            main = (
                KbArticle.objects.filter(source=KbSource.PACKAGE, id=article_id)
                .exclude(replaced_by="")
                .values_list("replaced_by", flat=True)
                .first()
            )
            article = visible_articles().filter(id=main).first() if main else None
            if article is None:
                raise Http404
            replaced_from = article_id
        context = {"replaced_from": replaced_from}
        return Response(KbArticleSerializer(article, context=context).data)


class AnyAccept(BaseContentNegotiation):
    """Снимок отдаётся при любом ``Accept``; ошибки — первым рендерером (JSON)."""

    def select_parser(self, request: Request, parsers: Any) -> BaseParser | None:
        return parsers[0] if parsers else None

    def select_renderer(
        self, request: Request, renderers: Any, format_suffix: str | None = None
    ) -> tuple[BaseRenderer, str]:
        return renderers[0], renderers[0].media_type


IMAGE_HEADERS = {
    "Cache-Control": "private, no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Disposition": "inline",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
}


class KbImageView(APIView):
    """GET /api/v1/kb/images/<имя> — снимок экрана из пакета (#263).

    ``ETag`` — SHA-256 содержимого: после новой загрузки пакета браузер получит новый снимок.
    304 тоже проходит вход и права.
    """

    content_negotiation_class = AnyAccept

    @extend_schema(
        operation_id="kb_image",
        summary="Снимок экрана для статьи базы знаний",
        tags=["kb"],
        responses={
            (200, "image/png"): OpenApiTypes.BINARY,
            (200, "image/jpeg"): OpenApiTypes.BINARY,
            304: OpenApiResponse(description="Снимок не изменился (If-None-Match)"),
            404: OpenApiResponse(description="Нет снимка или имя не по шаблону"),
        },
    )
    def get(self, request: Request, name: str) -> HttpResponse:
        path = f"img/{name}"
        # Имя не по шаблону — 404 без запроса к базе.
        # Содержимое (до 2 МБ) не читается, пока не ясно, что нужен ответ 200.
        image = (
            KbImage.objects.filter(name=path).only("sha256", "content_type").first()
            if IMAGE_NAME.fullmatch(path)
            else None
        )
        if image is None:
            raise Http404
        etag = f'"{image.sha256}"'
        matches = parse_etags(request.headers.get("If-None-Match", ""))
        if etag in matches or "*" in matches:
            response = HttpResponse(status=304)
        else:
            response = HttpResponse(bytes(image.content), content_type=image.content_type)
        response["ETag"] = etag
        for header, value in IMAGE_HEADERS.items():
            response[header] = value
        return response
