"""API заявок на подключение: список, ручной ввод, карточка, контакт, статус, переназначение.

ADR-0015. Права — ``IsApplicationStaff`` (руководитель и аккаунт-менеджер), какие заявки —
``application_filter``: чужая заявка отвечает так же, как несуществующая (404). В заявке
персональные данные контактного лица: просмотр списка и карточки пишется в журнал доступа,
детали журнала — без персональных данных; в списке нет контактных данных (ИНН и название ИП —
тоже персональные данные, поэтому и список пишется в журнал).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import applications as ops
from support.api.permissions import IsApplicationStaff
from support.audit import acting_as, record
from support.models import Application, AuditAction, ClientCompany, StaffMember
from support.scope import application_filter
from support.services.applications import (
    CLOSING_STATUSES,
    OPEN_STATUSES,
    ApplicationRuleError,
    ApplicationSource,
    ApplicationStatus,
    RejectReason,
)

MANUAL_SOURCES = [s.value for s in ApplicationSource if s is not ApplicationSource.SITE]
ALL_STATUSES = [s.value for s in ApplicationStatus]
CLOSE_STATUSES = sorted(s.value for s in CLOSING_STATUSES)
_CAMEL = {
    "received_at": "receivedAt",
    "contact_name": "contactName",
    "contact_phone": "contactPhone",
    "contact_email": "contactEmail",
    "__all__": "detail",
}


def _person(staff: StaffMember | None) -> dict[str, Any] | None:
    return None if staff is None else {"id": str(staff.id), "fullName": staff.full_name}


def _overdue(app: Application, now: datetime) -> bool:
    due = app.first_contact_due_at
    return app.first_contact_at is None and due is not None and due <= now


def _item(app: Application, now: datetime, flags: ops.InnFlags) -> dict[str, Any]:
    """Строка списка — без контактных данных клиента; пометки по ИНН (ADR-0015)."""
    return {
        "id": str(app.id),
        "number": app.number,
        "receivedAt": app.received_at,
        "organization": app.organization,
        "inn": app.inn,
        "status": app.status,
        "assignee": _person(app.assignee),
        "firstContactDueAt": app.first_contact_due_at,
        "firstContactAt": app.first_contact_at,
        "overdue": _overdue(app, now),
        "innElsewhere": flags.elsewhere,
        "companyMatch": flags.company_match,
        "companyId": str(app.company_id) if app.company_id else None,
    }


def _card(app: Application) -> dict[str, Any]:
    events = app.events.select_related("staff")
    now = timezone.now()
    company = (
        ClientCompany.objects.filter(pk=app.company_id).values("id", "name").first()
        if app.company_id
        else None
    )
    return _item(app, now, ops.inn_flags([app], now)[app.pk]) | {
        "company": None if company is None else {"id": str(company["id"]), "name": company["name"]},
        "channel": app.source,
        "contactName": app.contact_name,
        "contactPhone": app.contact_phone,
        "contactEmail": app.contact_email,
        "services": app.services,
        "rejectReason": app.reject_reason,
        "duplicateOf": app.duplicate_of.number if app.duplicate_of else None,
        "closedAt": app.closed_at,
        "consent": (
            None
            if app.consent_at is None
            else {"version": app.consent_version, "at": app.consent_at}
        ),
        "events": [
            {
                "kind": e.kind,
                "at": e.created_at,
                "staff": _person(e.staff),
                "channel": e.channel or None,
                "text": e.text or None,
                "details": e.details,
            }
            for e in events
        ],
    }


def _queue_key(app: Application) -> tuple[bool, bool, float, float]:
    """Без первого контакта — первыми, среди них без срока первыми, затем по сроку; дальше новые."""
    contacted = app.first_contact_at is not None
    due = app.first_contact_due_at
    return (
        contacted,
        contacted or due is not None,
        0.0 if contacted or due is None else due.timestamp(),
        -app.received_at.timestamp(),
    )


def _visible(request: Request) -> QuerySet[Application]:
    rule = application_filter(request.user, timezone.now())
    if rule is None:  # pragma: no cover - IsApplicationStaff не пропустит
        raise Http404
    return Application.objects.filter(rule).select_related("assignee", "duplicate_of")


def _visible_app(request: Request, application_id: UUID) -> Application:
    app = _visible(request).filter(pk=application_id).first()
    if app is None:
        raise Http404
    return app


def _rule(error: ApplicationRuleError) -> ValidationError:
    return ValidationError({"detail": str(error)})


def _invalid(error: DjangoValidationError) -> ValidationError:
    return ValidationError({_CAMEL.get(k, k): v for k, v in error.message_dict.items()})


def _changed(request: Request, app: Application, **details: Any) -> None:
    with acting_as(request.user):
        record(
            AuditAction.APPLICATION_CHANGED,
            object_type="support.application",
            object_id=str(app.id),
            details={"number": app.number, **details},
        )


class ApplicationItemSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    receivedAt = serializers.DateTimeField()
    organization = serializers.CharField()
    inn = serializers.CharField()
    status = serializers.ChoiceField(ALL_STATUSES)
    assignee = serializers.DictField(allow_null=True)
    firstContactDueAt = serializers.DateTimeField(allow_null=True)
    firstContactAt = serializers.DateTimeField(allow_null=True)
    overdue = serializers.BooleanField()
    innElsewhere = serializers.CharField(
        allow_null=True, help_text="Имя другого АМ, у которого уже есть этот ИНН"
    )
    companyMatch = serializers.BooleanField(help_text="В копии Core есть компания с этим ИНН")
    companyId = serializers.UUIDField(allow_null=True, help_text="Связанная компания")


class ApplicationCardSchema(ApplicationItemSchema):
    channel = serializers.CharField(help_text="Источник: site, phone, email, other")
    contactName = serializers.CharField()
    contactPhone = serializers.CharField()
    contactEmail = serializers.CharField()
    services = serializers.CharField()
    rejectReason = serializers.CharField(allow_null=True)
    duplicateOf = serializers.IntegerField(allow_null=True)
    closedAt = serializers.DateTimeField(allow_null=True)
    consent = serializers.DictField(
        allow_null=True, help_text="Согласие с сайта: version, at; у ручной заявки — null"
    )
    company = serializers.DictField(allow_null=True, help_text="Связанная компания: id, name")
    events = serializers.ListField(child=serializers.DictField())


class ApplicationCreateSerializer(serializers.Serializer[Any]):
    channel = serializers.ChoiceField(MANUAL_SOURCES, help_text="Откуда заявка: звонок, письмо")
    receivedAt = serializers.DateTimeField(required=False)
    organization = serializers.CharField(max_length=255)
    inn = serializers.CharField(max_length=20)
    contactName = serializers.CharField(max_length=150)
    contactPhone = serializers.CharField(max_length=32, required=False, allow_blank=True)
    contactEmail = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    services = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class ApplicationContactSerializer(serializers.Serializer[Any]):
    channel = serializers.ChoiceField(MANUAL_SOURCES)
    text = serializers.CharField(max_length=2000, allow_blank=True, default="")


class ApplicationCloseSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(CLOSE_STATUSES)
    rejectReason = serializers.ChoiceField([r.value for r in RejectReason], required=False)
    duplicateOf = serializers.IntegerField(required=False, help_text="Номер основной заявки")


class ApplicationAssigneeSerializer(serializers.Serializer[Any]):
    assignee = serializers.UUIDField()


class ApplicationsView(APIView):
    """GET — список видимых заявок; POST — ручной ввод заявки."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_list",
        summary="Заявки на подключение",
        description="Без первого контакта — первыми, по сроку; без срока — первыми из них.",
        tags=["applications"],
        parameters=[
            OpenApiParameter(
                "status", str, required=False, description="open (по умолчанию), all или статус"
            )
        ],
        responses=ApplicationItemSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        wanted = request.query_params.get("status", "open")
        apps = _visible(request)
        if wanted == "open":
            apps = apps.filter(status__in=[s.value for s in OPEN_STATUSES])
        elif wanted in ApplicationStatus:
            apps = apps.filter(status=wanted)
        elif wanted != "all":
            raise ValidationError({"status": "Неизвестный статус"})
        now = timezone.now()
        rows = sorted(apps, key=_queue_key)
        with acting_as(request.user):
            record(AuditAction.APPLICATIONS_VIEWED, details={"status": wanted, "count": len(rows)})
        flags = ops.inn_flags(rows, now)
        return Response([_item(app, now, flags[app.pk]) for app in rows])

    @extend_schema(
        operation_id="applications_create",
        summary="Завести заявку вручную",
        description="Заявку аккаунт-менеджера получает он сам, она сразу «В работе». "
        "Заявку руководителя консоль распределяет сама.",
        tags=["applications"],
        request=ApplicationCreateSerializer,
        responses={201: ApplicationCardSchema},
    )
    def post(self, request: Request) -> Response:
        body = ApplicationCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        new = ops.NewApplication(
            source=ApplicationSource(data["channel"]),
            received_at=data.get("receivedAt") or timezone.now(),
            organization=data["organization"],
            inn=data["inn"],
            contact_name=data["contactName"],
            contact_phone=data.get("contactPhone", ""),
            contact_email=data.get("contactEmail", ""),
            services=data.get("services", ""),
        )
        try:
            with transaction.atomic():
                app = ops.create_application(new, request.user)
                _changed(request, app, action="created", source=new.source.value,
                         assignee=str(app.assignee_id) if app.assignee_id else None)  # fmt: skip
        except ApplicationRuleError as error:
            raise _rule(error) from None
        except DjangoValidationError as error:
            raise _invalid(error) from None
        return Response(_card(_visible_app(request, app.id)), status=status.HTTP_201_CREATED)


class AssigneeOptionSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    fullName = serializers.CharField()
    load = serializers.IntegerField()


class ApplicationCounterSchema(serializers.Serializer[Any]):
    waiting = serializers.IntegerField(help_text="Открытые заявки без первого контакта")


class ApplicationCounterView(APIView):
    """GET /api/v1/applications/counter/ — число на пункте меню «Заявки».

    Только число, без данных заявок, поэтому в журнал доступа не пишется (ADR-0015).
    """

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_counter",
        summary="Заявки без первого контакта",
        description="Среди видимых сотруднику: у АМ — свои и тех, кого он замещает; у "
        "руководителя — все, включая очередь без ответственного.",
        tags=["applications"],
        responses=ApplicationCounterSchema,
    )
    def get(self, request: Request) -> Response:
        waiting = (
            _visible(request)
            .filter(status__in=[s.value for s in OPEN_STATUSES], first_contact_at__isnull=True)
            .count()
        )
        return Response({"waiting": waiting})


class CompanyOptionSchema(serializers.Serializer[Any]):
    id = serializers.UUIDField(allow_null=True)
    name = serializers.CharField(allow_null=True)
    inn = serializers.CharField(allow_null=True)
    owner = serializers.CharField(allow_null=True, help_text="Ответственный АМ; пусто — свободна")
    mine = serializers.BooleanField(help_text="Закреплена за ответственным заявки")


class ApplicationLinkSerializer(serializers.Serializer[Any]):
    company = serializers.UUIDField()


class ApplicationLinkSchema(ApplicationCardSchema):
    movedTickets = serializers.IntegerField(help_text="Сколько обращений прежнего АМ передано")


def _option(match: ops.CompanyMatch, app: Application, lead: bool) -> dict[str, Any]:
    """Компания для связи. По компании другого АМ аккаунт-менеджер видит только имя АМ."""
    owner = match.owner
    mine = owner is not None and owner.pk == app.assignee_id
    if owner is not None and not mine and not lead:
        return {"id": None, "name": None, "inn": None, "owner": owner.full_name, "mine": False}
    return {
        "id": str(match.company_id),
        "name": match.name,
        "inn": match.inn,
        "owner": owner.full_name if owner else None,
        "mine": mine,
    }


class ApplicationCompaniesView(APIView):
    """GET …/companies/ — компании Core для связи: по ИНН заявки или поиск среди свободных."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_companies",
        summary="Компании для связи с заявкой",
        description="Без q — компании с тем же ИНН. С q (от 2 символов) — свободные компании по "
        "названию или ИНН, только название и ИНН (исключение ADR-0015 из правила видимости). "
        "Просмотр пишется в журнал доступа без текста запроса.",
        tags=["applications"],
        parameters=[OpenApiParameter("q", str, required=False)],
        responses=CompanyOptionSchema(many=True),
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        app = _visible_app(request, application_id)
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        now = timezone.now()
        query = request.query_params.get("q")
        if query is None:
            matches, kind = ops.inn_matches(app.inn, now), "inn"
        elif len(query.strip()) < 2:
            raise ValidationError({"q": "Не меньше 2 символов"})
        else:
            matches, kind = ops.free_companies(query, now), "search"
        lead = request.user.role == "lead"
        rows = [_option(match, app, lead) for match in matches]
        with acting_as(request.user):
            record(
                AuditAction.APPLICATION_VIEWED,
                object_type="support.application",
                object_id=str(app.id),
                details={"number": app.number, "companies": kind, "found": len(rows)},
            )
        return Response(rows)


class ApplicationLinkView(APIView):
    """POST …/link/ — связать заявку с компанией Core после подтверждения АМ."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_link",
        summary="Связать заявку с компанией",
        description="Компания закрепляется за АМ заявки. Компанию другого АМ связывает только "
        "руководитель; открытые обращения прежнего АМ переходят к АМ заявки. Отменить нельзя.",
        tags=["applications"],
        request=ApplicationLinkSerializer,
        responses=ApplicationLinkSchema,
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        app = _visible_app(request, application_id)
        body = ApplicationLinkSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        try:
            result = ops.link_application(app.id, body.validated_data["company"], request.user)
        except ApplicationRuleError as error:
            raise _rule(error) from None
        card = _card(_visible_app(request, app.id))
        return Response(card | {"movedTickets": result.moved_tickets})


class ApplicationAssigneesView(APIView):
    """GET /api/v1/applications/assignees/ — кому руководитель может переназначить заявку."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_assignees",
        summary="Аккаунт-менеджеры для переназначения",
        description="Только руководитель. Активные, не отсутствующие; нагрузка — как при "
        "распределении.",
        tags=["applications"],
        responses=AssigneeOptionSchema(many=True),
    )
    def get(self, request: Request) -> Response:
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        if request.user.role != "lead":
            raise PermissionDenied("Список доступен только руководителю")
        pool = {c.id: c.load for c in ops.candidates(timezone.now())}
        people = StaffMember.objects.filter(pk__in=pool).order_by("full_name")
        return Response(
            [{"id": str(p.id), "fullName": p.full_name, "load": pool[p.id]} for p in people]
        )


class ApplicationView(APIView):
    """GET /api/v1/applications/{id}/ — карточка заявки с журналом."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_retrieve",
        summary="Заявка",
        tags=["applications"],
        responses=ApplicationCardSchema,
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        app = _visible_app(request, application_id)
        with acting_as(request.user):
            record(
                AuditAction.APPLICATION_VIEWED,
                object_type="support.application",
                object_id=str(app.id),
                details={"number": app.number},
            )
        return Response(_card(app))


class ApplicationContactView(APIView):
    """POST …/contacts/ — записать контакт; первый контакт ставит «В работе»."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_contact",
        summary="Записать контакт",
        tags=["applications"],
        request=ApplicationContactSerializer,
        responses=ApplicationCardSchema,
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        app = _visible_app(request, application_id)
        body = ApplicationContactSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        channel = ApplicationSource(body.validated_data["channel"])
        try:
            with transaction.atomic():
                ops.record_contact(app.id, request.user, channel, body.validated_data["text"])
                _changed(request, app, action="contact", channel=channel.value)
        except ApplicationRuleError as error:
            raise _rule(error) from None
        return Response(_card(_visible_app(request, app.id)))


class ApplicationStatusView(APIView):
    """POST …/status/ — закрыть: отказ с причиной, дубль по номеру основной, спам."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_close",
        summary="Закрыть заявку",
        description="Основная заявка дубля ищется только среди видимых сотруднику.",
        tags=["applications"],
        request=ApplicationCloseSerializer,
        responses=ApplicationCardSchema,
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        app = _visible_app(request, application_id)
        body = ApplicationCloseSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        original_id = None
        if "duplicateOf" in data:
            # Невидимая основная — тот же ответ, что несуществующая: ни ИНН, ни статус чужой
            # заявки не раскрываются (ревью плана #105 и #106).
            original_id = (
                _visible(request)
                .filter(number=data["duplicateOf"])
                .values_list("pk", flat=True)
                .first()
            )
            if original_id is None:
                raise ValidationError({"detail": "Основная заявка не найдена"})
        reason = RejectReason(data["rejectReason"]) if "rejectReason" in data else None
        try:
            with transaction.atomic():
                ops.change_status(
                    app.id,
                    request.user,
                    ApplicationStatus(data["status"]),
                    reason=reason,
                    original_id=original_id,
                )
                _changed(request, app, action="status", status=data["status"],
                         reason=reason.value if reason else None,
                         original=data.get("duplicateOf"))  # fmt: skip
        except ApplicationRuleError as error:
            raise _rule(error) from None
        return Response(_card(_visible_app(request, app.id)))


class ApplicationAssigneeView(APIView):
    """POST …/assignee/ — переназначить; только руководитель."""

    permission_classes = [IsApplicationStaff]

    @extend_schema(
        operation_id="applications_reassign",
        summary="Переназначить заявку",
        description="Только руководитель; на активного аккаунт-менеджера.",
        tags=["applications"],
        request=ApplicationAssigneeSerializer,
        responses=ApplicationCardSchema,
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        assert isinstance(request.user, StaffMember)  # IsApplicationStaff
        if request.user.role != "lead":
            raise PermissionDenied("Переназначает только руководитель")
        app = _visible_app(request, application_id)
        body = ApplicationAssigneeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        target = body.validated_data["assignee"]
        try:
            with transaction.atomic():
                ops.reassign(app.id, request.user, target)
                _changed(request, app, action="assignee", to=str(target))
        except ApplicationRuleError as error:
            raise _rule(error) from None
        return Response(_card(_visible_app(request, app.id)))
