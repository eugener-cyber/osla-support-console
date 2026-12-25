"""Разрешения staff API (ADR-0002)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

from rest_framework.permissions import BasePermission

if TYPE_CHECKING:  # DRF импортирует этот модуль, пока сам ещё загружается.
    from rest_framework.request import Request
    from rest_framework.views import APIView


OUTSIDE_NETWORK = "Доступ к SupDesk — только из сети OSLA или через VPN"
CLIENT_UNAVAILABLE = "Поддержка временно недоступна, повторите через минуту"


def _outside_network(request: Request, staff: Any) -> NoReturn:
    """403 с кодом ``outside_network``; в журнал — одна запись на сессию (#73)."""
    from rest_framework.exceptions import PermissionDenied

    from support.audit import acting_as, record
    from support.models import AuditAction
    from support.network import DENIED_KEY

    if not request.session.get(DENIED_KEY):
        request.session[DENIED_KEY] = True
        with acting_as(staff):
            record(AuditAction.NETWORK_DENIED)
    # Код в теле ответа: по нему интерфейс уводит на страницу входа с понятным текстом.
    raise PermissionDenied({"detail": OUTSIDE_NETWORK, "code": "outside_network"})


class IsActiveStaff(BasePermission):
    """Только сотрудник консоли, не заблокированный на момент запроса.

    Блокировка читается из БД в каждом запросе, а не из сессии: заблокированный после
    входа теряет доступ со следующего запроса. Пользователь Core с JWT ASU сотрудником
    не является и получает 403.
    """

    message = "Доступ только для сотрудников SupDesk"

    def has_permission(self, request: Request, view: APIView) -> bool:
        from support.models import StaffMember  # модели доступны только после загрузки apps

        user = request.user
        if not isinstance(user, StaffMember):
            return False
        if not StaffMember.objects.filter(pk=user.pk, is_blocked=False).exists():
            return False
        from support.network import inside

        if not inside(request):
            _outside_network(request, user)
        return True


class IsAuditor(IsActiveStaff):
    """Только аудитор ИБ: журнал доступа читает и выгружает он один (ТЗ «Кто работает»)."""

    message = "Журнал доступа доступен только аудитору ИБ"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return (
            super().has_permission(request, view)
            and getattr(request.user, "role", None) == "auditor"
        )


class IsAdmin(IsActiveStaff):
    """Только администратор консоли: заводит сотрудников, меняет роли, блокирует (ADR-0002)."""

    message = "Сотрудниками управляет администратор SupDesk"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) == (
            "admin"
        )


class IsLead(IsActiveStaff):
    """Только руководитель: закрепления компаний и замещения (ADR-0002, #128)."""

    message = "Закрепления и замещения меняет руководитель"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) == (
            "lead"
        )


class IsTicketLead(IsLead):
    """Исполнителя обращения меняет только руководитель (#285, П5)."""

    message = "Исполнителя меняет руководитель"


class CanChangeWorkHours(IsActiveStaff):
    """Рабочие часы службы — руководителю и администратору (решение Архитектора 20.12.2026, #139)."""

    message = "Рабочие часы службы меняют руководитель и администратор"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "admin",
        )


class CanMarkStages(IsActiveStaff):
    """Руководитель и аккаунт-менеджер: ручные отметки этапов 1–2 (ADR-0012, ADR-0015).

    Чью компанию можно отмечать, решает область видимости (ADR-0002): аккаунт-менеджер —
    своих клиентов и клиентов замещаемого. Инженер компании эскалаций видит, но не отмечает.
    """

    message = "Отмечать этапы может руководитель или аккаунт-менеджер компании"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
        )


class IsApplicationStaff(IsActiveStaff):
    """Заявки на подключение — руководителю и аккаунт-менеджерам (ADR-0015)."""

    message = "Заявки доступны руководителю и аккаунт-менеджерам"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
        )


class IsDashboardViewer(IsActiveStaff):
    """Руководитель (вся служба) и аккаунт-менеджер (своя строка): дашборд по ТЗ — только им.

    Администратор и аудитор данных компаний не видят (ADR-0002), у L3 дашборда нет.
    """

    message = "Дашборд доступен руководителю и аккаунт-менеджерам"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
        )


class IsClientMember(BasePermission):
    """Пользователь OSLA с JWT ASU, который состоит в компании из токена (запрет по умолчанию).

    Проверяется по копии Core (ADR-0007): пользователь есть, не удалён, активен и не заблокирован,
    а его членство в компании из токена не удалено. Копия отказала — пользователь перечитывается
    из Core (#305); Core не ответил — 503, а не отказ. Найденные пользователь и компания кладутся в
    ``request.client_user`` и ``request.client_membership``, срок вызовов Core — в
    ``request.core_deadline``.
    """

    message = "Обращения доступны только пользователям компаний-клиентов OSLA"

    def has_permission(self, request: Request, view: APIView) -> bool:
        from time import monotonic
        from uuid import UUID

        from support.api.company_permissions import CoreNotAnswering
        from support.asu_gateway import ServiceUnavailable
        from support.core.on_demand import BUDGET_SECONDS, find_or_load
        from support.core.sync import refresh_user
        from support.models import CompanyMembership, StaffMember

        user = request.user
        if isinstance(user, StaffMember) or not getattr(user, "is_authenticated", False):
            return False
        try:
            user_id = UUID(str(getattr(user, "id", None)))
            company_id = UUID(str(getattr(user, "company_id", None)))
        except ValueError:
            return False

        def find() -> CompanyMembership | None:
            return (
                CompanyMembership.objects.select_related("user")
                .filter(
                    user_id=user_id,
                    company_id=company_id,
                    removed_at__isnull=True,
                    user__removed_at__isnull=True,
                    user__is_active=True,
                    user__is_blocked=False,
                )
                .first()
            )

        deadline = monotonic() + BUDGET_SECONDS
        try:
            membership = find_or_load(
                "user",
                user_id,
                mark=f"user:{user_id}:{company_id}",
                find=find,
                refresh=refresh_user,
                deadline=deadline,
            )
        except ServiceUnavailable as exc:
            raise CoreNotAnswering(CLIENT_UNAVAILABLE) from exc
        if membership is None:
            return False
        request.client_user = membership.user  # type: ignore[attr-defined]
        request.client_membership = membership  # type: ignore[attr-defined]
        request.core_deadline = deadline  # type: ignore[attr-defined]
        return True


class IsProblemStaff(IsActiveStaff):
    """Проблемы продукта (#226): аккаунт-менеджер, инженер и руководитель.

    Администратор, аудитор и продажи данных обращений не видят — им 403.
    """

    message = "Проблемы доступны аккаунт-менеджерам, инженерам и руководителю"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
            "engineer",
        )


class CanEscalate(IsActiveStaff):
    """Руководитель и аккаунт-менеджер: выбор инженера L3 для эскалации (#210).

    Какую компанию можно эскалировать, решает область видимости в ``support.escalations``.
    """

    message = "Эскалирует руководитель или аккаунт-менеджер компании"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
        )


class IsIncidentManager(IsActiveStaff):
    """Объявить, править, закрыть и отменить инцидент SEV (#249): руководитель и инженер L3."""

    message = "Инцидентами управляют руководитель и инженер L3"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "engineer",
        )


class IsTicketStaff(IsActiveStaff):
    """Групповые действия с обращениями (#267): аккаунт-менеджер, инженер и руководитель.

    Это роли с ненулевой областью видимости. Администратор, аудитор и продажи получают 403
    до разбора запроса: номеров и причин отказов они не видят.
    """

    message = "Групповые действия доступны аккаунт-менеджерам, инженерам и руководителю"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
            "engineer",
        )


class CanChangeTicketRouting(CanChangeWorkHours):
    """Правила «тип → очередь» — руководителю и администратору, как рабочие часы (#285)."""

    message = "Правила очередей меняют руководитель и администратор"


class IsMacroStaff(IsActiveStaff):
    """Макросы (#331): те, кто отвечает на обращения, и руководитель."""

    message = "Макросами пользуются сотрудники, которые отвечают на обращения"

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and getattr(request.user, "role", None) in (
            "lead",
            "operator",
            "engineer",
            "commercial",
        )


class IsMacroLead(IsLead):
    """Историю макроса смотрит и возвращает версии только руководитель (#331)."""

    message = "История макросов доступна руководителю"
