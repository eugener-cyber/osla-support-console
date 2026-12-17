"""Лента пользователя: GET /api/v1/companies/{id}/users/{id}/feed/ (#80, ADR-0011)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final
from uuid import UUID

from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.audit import acting_as, record
from support.models import AuditAction, ClientCompany, CompanyMembership, ProductEvent
from support.scope import ensure_visible, scope_for
from support.services.feed import sessions, shown_events, without_duplicate_failures

WINDOW: Final = timedelta(days=30)
LIMIT: Final = 500  # до пагинации (#68): последние 500 событий окна


def _event(event: ProductEvent) -> dict[str, Any]:
    """Событие в форме FeedEvent фронтенда. Объект — только тип и номер."""
    d, base = event.data, {"kind": event.type, "id": str(event.event_id), "at": event.occurred_at}
    match event.type:
        case "user_login":
            return base | {"method": d["method"]}
        case "screen_viewed":
            return base | {"screen": d["screen"]}
        case "scenario_step":
            return base | {"scenario": d["scenario"], "step": d["step"], "status": d["status"]}
        case "permission_denied":
            return base | {"module": d["module"], "permission": d["permission_alias"],
                           "action": d["action_name"]}  # fmt: skip
        case "action_failed":
            return base | {"module": d["module"], "objectType": d["object_type"],
                           "objectNumber": d["object_id"], "httpStatus": d["http_status"],
                           "errorCode": d["error_code"]}  # fmt: skip
        case "client_error":
            return base | {"screen": d["screen"], "action": d["action"], "errorKind": d["kind"]}
        case _:  # user_logout
            return base


FeedSchema = inline_serializer(
    "UserFeed",
    {
        "companyId": serializers.UUIDField(),
        "userId": serializers.UUIDField(),
        "userName": serializers.CharField(),
        "companyName": serializers.CharField(),
        "truncated": serializers.BooleanField(),
        "sessions": serializers.ListField(child=serializers.DictField()),
    },
)


class UserFeedView(APIView):
    """Сессии и события пользователя в компании за 30 дней."""

    @extend_schema(
        operation_id="user_feed",
        summary="Лента пользователя",
        description="Последние 30 дней, не больше 500 событий; truncated — показаны не все.",
        tags=["feed"],
        parameters=[OpenApiParameter("failuresOnly", bool, required=False)],
        responses=FeedSchema,
    )
    def get(self, request: Request, company_id: UUID, user_id: UUID) -> Response:
        now = timezone.now()
        ensure_visible(scope_for(request.user, now), company_id)
        membership = (
            CompanyMembership.objects.filter(company_id=company_id, user_id=user_id)
            .select_related("user")
            .first()
        )
        company = ClientCompany.objects.filter(pk=company_id).first()
        if membership is None or company is None:
            raise Http404
        failures = request.query_params.get("failuresOnly") in {"1", "true"}
        recent = list(
            ProductEvent.objects.filter(
                company_id=company_id, user_id=user_id, occurred_at__gte=now - WINDOW
            ).order_by("-occurred_at", "-event_id")[: LIMIT + 1]
        )
        found = sessions(without_duplicate_failures(recent[:LIMIT]))
        body = []
        for session in found:
            events = shown_events(session, failures_only=failures)
            if events:
                body.append({
                    "id": str(session.id), "platform": session.platform,
                    "startedAt": session.started_at, "endedAt": session.ended_at,
                    "events": [_event(e) for e in events],
                })  # fmt: skip
        with acting_as(request.user):
            record(
                AuditAction.FEED_VIEWED,
                company_id=company_id,
                object_type="client_user",
                object_id=str(user_id),
                details={"filter": "failures" if failures else "all"},
            )
        return Response({
            "companyId": str(company_id), "userId": str(user_id),
            "userName": membership.user.full_name, "companyName": company.name,
            "truncated": len(recent) > LIMIT, "sessions": body,
        })  # fmt: skip
