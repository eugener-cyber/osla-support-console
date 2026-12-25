"""Вход сотрудников через Яндекс ID, выход и «кто я» (ADR-0002, #47).

Любой отказ входа — редирект на ``/login?error=<причина>`` фронтенда и запись в журнал с
причиной и логином, без токенов. Причины: ``state``, ``yandex_error``, ``unavailable``,
``not_in_org``, ``blocked_in_360``, ``no_2fa``, ``not_staff``, ``uid_mismatch``, ``blocked``,
``outside_hours``, ``network`` — адрес не из сети OSLA (#73).

Без записи в журнал (#148): ``too_many`` — превышен лимит частоты, и возврат от Яндекса без
начатого входа (``state``): это не попытка входа, Яндекс в нём не участвовал.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from typing import Any, Final
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.http import HttpResponseRedirect
from django.middleware.csrf import rotate_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.authentication import SESSION_STAFF_KEY, StaffSessionAuthentication
from support.api.throttles import StaffLoginThrottle
from support.audit import SYSTEM, acting_as, record
from support.catalog.calendar import StoredCalendar
from support.models import AuditAction, StaffMember
from support.modules import enabled_modules
from support.network import inside
from support.services.staff_login import login_matches, session_expiry
from support.work_hours import current_schedule
from support.yandex.gateway import (
    Pkce,
    Profile,
    Yandex360Gateway,
    YandexContractError,
    YandexIdGateway,
    YandexRefused,
    YandexUnavailable,
)

logger = logging.getLogger(__name__)

OAUTH_KEY: Final = "yandex_oauth"
PENDING_LOGIN_SECONDS: Final = 600


class Denied(Exception):
    def __init__(self, reason: str, login: str = "") -> None:
        super().__init__(reason)
        self.reason, self.login = reason, login


def _to_login(reason: str) -> HttpResponseRedirect:
    return HttpResponseRedirect(f"/login?{urlencode({'error': reason})}")


def _limited(request: Request, view: APIView) -> bool:
    """Лимит входа — до любой работы с сессией и журналом (решение Архитектора 20.12.2026)."""
    return not StaffLoginThrottle().allow_request(request, view)


def _deny(reason: str, login: str = "") -> HttpResponseRedirect:
    with acting_as(SYSTEM):
        record(AuditAction.STAFF_LOGIN_DENIED, details={"reason": reason, "login": login})
    return _to_login(reason)


class YandexLoginView(APIView):
    """GET /auth/yandex/login/ — начать вход: редирект на Яндекс ID с PKCE и ``state``."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def get(self, request: Request) -> HttpResponseRedirect:
        if _limited(request, self):
            return _to_login("too_many")
        if not inside(request):
            return _deny("network")
        pkce, state = Pkce.new(), secrets.token_urlsafe(32)
        request.session[OAUTH_KEY] = {"state": state, "verifier": pkce.verifier}
        # Сессия до входа нужна минут на десять; при входе срок перезапишет set_expiry(expiry).
        request.session.set_expiry(PENDING_LOGIN_SECONDS)
        with YandexIdGateway() as ids:
            return HttpResponseRedirect(ids.authorize_url(state, pkce))


class YandexCallbackView(APIView):
    """GET /auth/yandex/callback/ — Яндекс вернул код: проверить и открыть сессию."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def get(self, request: Request) -> HttpResponseRedirect:
        if _limited(request, self):
            return _to_login("too_many")
        if not inside(request):
            return _deny("network")
        started = request.session.pop(OAUTH_KEY, None)
        params = request.query_params
        state = params.get("state", "")
        if not started:
            logger.info("Возврат от Яндекса без начатого входа")
            return _to_login("state")
        if not hmac.compare_digest(state.encode(), started["state"].encode()):
            return _deny("state")
        if params.get("error") or not params.get("code"):
            return _deny("yandex_error")
        try:
            staff, expiry = _admit(params["code"], started["verifier"])
        except Denied as denied:
            return _deny(denied.reason, denied.login)
        except (YandexUnavailable, YandexContractError) as exc:
            logger.warning("Вход через Яндекс не удался: %s", exc)
            return _deny("unavailable")
        request.session.cycle_key()
        # Вход идёт не через auth.login: CSRF-токен, выданный до входа, меняем сами (ревью #76).
        rotate_token(request._request)
        request.session[SESSION_STAFF_KEY] = str(staff.id)
        request.session.set_expiry(expiry)
        with acting_as(staff):
            record(
                AuditAction.STAFF_LOGIN,
                object_type="staff",
                object_id=str(staff.id),
                details={"until": expiry.isoformat()},
            )
        return HttpResponseRedirect("/")


def _admit(code: str, verifier: str) -> tuple[StaffMember, Any]:
    """Проверки входа по порядку ADR-0002; отказ — ``Denied``."""
    with YandexIdGateway() as ids:
        try:
            token = ids.exchange(code, verifier)
        except YandexRefused:
            raise Denied("yandex_error") from None
        profile = ids.profile(token)
    # Порядок важен (ревью #74): членство в 360 проверяется по uid ДО привязки по логину.
    # Login.matches считает «ivanov» равным «ivanov@osla.ru», и личный аккаунт с тем же
    # логином без этой проверки привязался бы к сотруднику.
    with Yandex360Gateway() as directory:
        org_user = directory.find(profile.uid)
    if org_user is None:
        raise Denied("not_in_org", profile.login)
    if not org_user.is_enabled:
        raise Denied("blocked_in_360", profile.login)
    if not org_user.has_2fa:
        raise Denied("no_2fa", profile.login)
    staff = _find(profile)
    if staff.is_blocked:
        raise Denied("blocked", profile.login)
    expiry = session_expiry(
        timezone.now(),
        current_schedule(),
        StoredCalendar(),
        allow_outside_hours=settings.STAFF_LOGIN_OUTSIDE_HOURS,
    )
    if expiry is None:
        raise Denied("outside_hours", profile.login)
    if staff.yandex_uid is None:
        _bind(staff, profile.uid)
    return staff, expiry


def _find(profile: Profile) -> StaffMember:
    """Сотрудник по uid; если uid ещё не привязан — по логину (первый вход)."""
    staff = StaffMember.objects.filter(yandex_uid=profile.uid).first()
    if staff is not None:
        return staff
    found = [
        s
        for s in StaffMember.objects.all()
        if login_matches(s.yandex_login, profile.login, profile.email)
    ]
    if len(found) != 1:
        raise Denied("not_staff", profile.login)
    if found[0].yandex_uid is not None:
        raise Denied("uid_mismatch", profile.login)
    return found[0]


def _bind(staff: StaffMember, uid: str) -> None:
    """Привязать uid при первом входе — только когда все проверки входа пройдены.

    Два одновременных первых входа (ревью #75): второй ждёт блокировку строки и видит uid,
    привязанный первым. Тот же uid — вход продолжается, другой — ``uid_mismatch``.
    """
    with transaction.atomic(), acting_as(staff):
        locked = StaffMember.objects.select_for_update(no_key=True).get(pk=staff.pk)
        if locked.yandex_uid == uid:
            return
        if locked.yandex_uid is not None:
            raise Denied("uid_mismatch", staff.yandex_login)
        locked.yandex_uid = uid
        locked.save(update_fields=["yandex_uid"])
        record(AuditAction.STAFF_BOUND, object_type="staff", object_id=str(staff.id))


MeSerializer = inline_serializer(
    "Me",
    {
        "id": serializers.UUIDField(),
        "fullName": serializers.CharField(),
        "role": serializers.CharField(),
        "sessionUntil": serializers.DateTimeField(),
        "feedback": serializers.BooleanField(help_text="Включены замечания о SupDesk (#172)"),
        "modules": inline_serializer(
            "MeModules",
            {"crm": serializers.BooleanField(help_text="Включён раздел «Продажи (CRM)» (#193)")},
        ),
    },
)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class MeView(APIView):
    """GET /api/v1/me/ — текущий сотрудник; заодно ставит куку CSRF для фронтенда."""

    @extend_schema(operation_id="me", summary="Текущий сотрудник", tags=["auth"],
                   responses=MeSerializer)  # fmt: skip
    def get(self, request: Request) -> Response:
        staff = request.user
        assert isinstance(staff, StaffMember)  # IsActiveStaff по умолчанию
        return Response(
            {
                "id": staff.id,
                "fullName": staff.full_name,
                "role": staff.role,
                "sessionUntil": request.session.get_expiry_date(),
                "feedback": settings.FEEDBACK_ENABLED,
                "modules": enabled_modules(),
            }
        )


class LogoutView(APIView):
    """POST /auth/logout/ — выход: сессия уничтожается целиком (``flush``)."""

    authentication_classes = [StaffSessionAuthentication]

    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        record(AuditAction.STAFF_LOGOUT, object_type="staff", object_id=str(request.user.pk))
        request.session.flush()
        return Response(status=status.HTTP_204_NO_CONTENT)
