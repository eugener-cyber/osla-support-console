"""Сделки CRM: API (#193, ADR-0018).

Порядок проверок: сначала общие проверки сотрудника (без входа — 401, как везде), потом модуль
(выключен — 404 любой роли), потом роль (только менеджер продаж и руководитель, иначе 403). Телефон и почта
в списках и карточке — маской; полностью — отдельным запросом ``contact/``, он пишется в журнал.
"""

from __future__ import annotations

from datetime import date
from typing import Any, NoReturn
from uuid import UUID

from django.conf import settings
from django.db.models import Q, QuerySet
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers, status
from rest_framework.exceptions import (
    APIException,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import IsActiveStaff
from support.api.portfolio import company_row
from support.api.throttles import DealCompanyMatchThrottle
from support.audit import acting_as, record
from support.deal_analytics import Period, sales_analytics
from support.deals import (
    EDITABLE,
    OWNER_ROLES,
    TASK_TEXT_MAX,
    NewDeal,
    add_task,
    company_match,
    create_deal,
    deal_from_application,
    link_company,
    lose,
    move,
    open_tasks,
    reassign,
    set_task_done,
    update_fields,
    without_active_owner,
)
from support.models import (
    Application,
    AuditAction,
    CompanyAssignment,
    Deal,
    DealTask,
    ModuleKey,
    StaffMember,
)
from support.modules import module_enabled
from support.services.deals import (
    DealClosedError,
    DealConflictError,
    DealForbiddenError,
    DealRuleError,
    Pipeline,
    mask_email,
    mask_phone,
    phone_digits,
)
from support.services.funnel import Stage

QUERY_MAX = 200
_CAMEL = {
    "title": "title", "inn": "inn", "contact_name": "contactName",
    "contact_phone": "contactPhone", "contact_email": "contactEmail", "amount": "amount",
    "source": "source", "utm": "utm",
}  # fmt: skip


class IsSalesStaff(IsActiveStaff):
    """Сделки — только менеджер продаж и руководитель (ADR-0018, продолжение ADR-0002).

    Порядок: сначала общие проверки сотрудника (вход, блокировка, сеть) — их ответ одинаков для
    любого маршрута; потом модуль — выключен, 404 любой роли; потом роль — 403.
    """

    message = "Сделки ведут менеджеры продаж и руководитель"

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        if not module_enabled(ModuleKey.CRM):
            raise Http404
        return getattr(request.user, "role", None) in {role.value for role in OWNER_ROLES}


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Сделка закрыта"


class DealView(APIView):
    permission_classes = [IsSalesStaff]

    def staff(self) -> StaffMember:
        assert isinstance(self.request.user, StaffMember)  # IsSalesStaff
        return self.request.user


def _rules(action: Any) -> Deal:
    try:
        deal: Deal = action()
    except DealConflictError as error:
        raise Conflict(str(error)) from None
    except DealForbiddenError as error:
        raise PermissionDenied(str(error)) from None
    except DealRuleError as error:
        raise ValidationError({"detail": str(error)}) from None
    except (Deal.DoesNotExist, Application.DoesNotExist):
        raise Http404 from None
    return deal


def _owner(deal: Deal) -> dict[str, Any]:
    owner = deal.owner
    return {"id": str(owner.pk), "fullName": owner.full_name,
            "active": not owner.is_blocked and owner.role in OWNER_ROLES}  # fmt: skip


def _item(deal: Deal) -> dict[str, Any]:
    return {
        "id": str(deal.pk), "number": deal.number, "pipeline": deal.pipeline,
        "stage": deal.stage, "title": deal.title, "inn": deal.inn,
        "amount": None if deal.amount is None else f"{deal.amount:.2f}",
        "phone": mask_phone(deal.contact_phone), "email": mask_email(deal.contact_email),
        "owner": _owner(deal), "closedAt": deal.closed_at, "createdAt": deal.created_at,
        "company": _company(deal),
    }  # fmt: skip


def _company(deal: Deal) -> dict[str, str] | None:
    company = deal.company
    return None if company is None else {"id": str(company.pk), "name": company.name}


def _application(deal: Deal) -> dict[str, Any] | None:
    """Заявка, из которой создана сделка (#212): только номер и id, без её данных."""
    app = deal.application
    return None if app is None else {"id": str(app.pk), "number": app.number}


def _card(deal: Deal) -> dict[str, Any]:
    return _item(deal) | {
        "contactName": deal.contact_name, "source": deal.source, "utm": deal.utm,
        "lossReason": deal.loss_reason, "lossText": deal.loss_text,
        "anonymized": deal.anonymized_at is not None,
        "application": _application(deal),
        "events": [
            {"kind": e.kind, "at": e.created_at, "details": e.details,
             "staff": e.staff.full_name if e.staff else None}
            for e in deal.events.select_related("staff")
        ],
    }  # fmt: skip


def _search(deals: QuerySet[Deal], query: str) -> QuerySet[Deal]:
    """Почта и телефон — только точное совпадение; название и ИНН — по подстроке."""
    if "@" in query:
        return deals.filter(contact_email__iexact=query)
    digits = phone_digits(query)
    if len(digits) >= 10:
        return deals.filter(phone_digits=digits)
    return deals.filter(Q(title__icontains=query) | Q(inn__contains=query))


def _fields(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError({"detail": "Ожидается объект"})
    return {key: data[camel] for key, camel in _CAMEL.items() if camel in data}


# Только для схемы: тело разбирают ``_fields`` и правила сделки.
NewDealSchema = inline_serializer(
    "NewDeal",
    {
        "pipeline": serializers.ChoiceField(choices=[p.value for p in Pipeline]),
        "title": serializers.CharField(),
        "ownerId": serializers.UUIDField(required=False),
        **{camel: serializers.CharField(required=False)
           for key, camel in _CAMEL.items() if key != "title"},
    },
)  # fmt: skip


DealChangesSchema = inline_serializer(
    "DealChanges", {camel: serializers.CharField(required=False) for camel in _CAMEL.values()}
)


class DealListView(DealView):
    """GET и POST /api/v1/deals/ — список с отборами и новая сделка."""

    @extend_schema(
        operation_id="deals_list",
        summary="Сделки",
        tags=["crm"],
        parameters=[
            OpenApiParameter("pipeline", str, enum=[p.value for p in Pipeline]),
            OpenApiParameter("mine", bool),
            OpenApiParameter("ownerless", bool, description="Без действующего ответственного"),
            OpenApiParameter("query", str, description="Название, ИНН; почта и телефон — точно"),
        ],
        responses=OpenApiResponse(description="Сделки, телефон и почта — маской"),
    )
    def get(self, request: Request) -> Response:
        params = request.query_params
        deals = Deal.objects.select_related("owner", "company").order_by("-created_at")
        if params.get("pipeline"):
            deals = deals.filter(pipeline=params["pipeline"])
        if params.get("mine") == "true":
            deals = deals.filter(owner=self.staff())
        if params.get("ownerless") == "true":
            deals = deals.filter(pk__in=without_active_owner().values("pk"))
        query = params.get("query", "").strip()[:QUERY_MAX]
        if query:
            deals = _search(deals, query)
        rows = [_item(deal) for deal in deals]
        with acting_as(self.staff()):
            # Текст поиска может быть телефоном или почтой: в журнал — только длина.
            record(AuditAction.DEALS_VIEWED, object_type="support.deal",
                   details={"count": len(rows), "query_length": len(query)})  # fmt: skip
        return Response(rows)

    @extend_schema(
        operation_id="deals_create",
        summary="Новая сделка",
        tags=["crm"],
        request=NewDealSchema,
        responses={201: OpenApiResponse(description="Карточка сделки"), 400: None},
    )
    def post(self, request: Request) -> Response:
        fields = _fields(request.data)
        data: dict[str, Any] = request.data  # type: ignore[assignment]  # _fields проверил: объект
        pipeline = str(data.get("pipeline", ""))
        if pipeline not in Pipeline.__members__.values():
            raise ValidationError({"detail": "Нет такой воронки"})
        title = str(fields.pop("title", ""))
        try:
            owner = UUID(str(data["ownerId"])) if data.get("ownerId") else None
        except ValueError:
            raise ValidationError({"detail": "Неверный ответственный"}) from None
        new = NewDeal(Pipeline(pipeline), title, fields)
        deal = _rules(lambda: create_deal(self.staff(), new, owner_id=owner))
        return Response(_card(deal), status=status.HTTP_201_CREATED)


class DealDetailView(DealView):
    """GET и PATCH /api/v1/deals/<id>/ — карточка (контакт маской) и правка полей."""

    @extend_schema(operation_id="deals_get", summary="Сделка", tags=["crm"],
                   responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def get(self, request: Request, deal_id: UUID) -> Response:
        deal = _rules(lambda: Deal.objects.select_related("owner", "company").get(pk=deal_id))
        with acting_as(self.staff()):
            record(AuditAction.DEAL_VIEWED, object_type="support.deal", object_id=str(deal.pk))
        return Response(_card(deal))

    @extend_schema(operation_id="deals_update", summary="Изменить сделку", tags=["crm"],
                   request=DealChangesSchema,
                   responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def patch(self, request: Request, deal_id: UUID) -> Response:
        changes = _fields(request.data)
        deal = _rules(lambda: update_fields(self.staff(), deal_id, changes))
        return Response(_card(deal))


class DealContactView(DealView):
    """GET /api/v1/deals/<id>/contact/ — телефон и почта полностью; каждый просмотр в журнал."""

    @extend_schema(operation_id="deals_contact", summary="Контакт сделки", tags=["crm"],
                   responses=OpenApiResponse(description="contactName, contactPhone, contactEmail"))  # fmt: skip
    def get(self, request: Request, deal_id: UUID) -> Response:
        deal = _rules(lambda: Deal.objects.get(pk=deal_id))
        with acting_as(self.staff()):
            record(AuditAction.DEAL_CONTACT_VIEWED, object_type="support.deal",
                   object_id=str(deal.pk))  # fmt: skip
        return Response({"contactName": deal.contact_name, "contactPhone": deal.contact_phone,
                         "contactEmail": deal.contact_email})  # fmt: skip


class StageSerializer(serializers.Serializer[dict[str, Any]]):
    stage = serializers.CharField()


class LossSerializer(serializers.Serializer[dict[str, Any]]):
    reason = serializers.CharField()
    text = serializers.CharField(allow_blank=True, max_length=2000)


class OwnerSerializer(serializers.Serializer[dict[str, Any]]):
    ownerId = serializers.UUIDField()


class DealStageView(DealView):
    """POST /api/v1/deals/<id>/stage/ — вперёд по воронке или «выиграно»."""

    @extend_schema(operation_id="deals_move", summary="Перевести сделку", tags=["crm"],
                   request=StageSerializer, responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = StageSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        stage = body.validated_data["stage"]
        return Response(_card(_rules(lambda: move(self.staff(), deal_id, stage))))


class DealLoseView(DealView):
    """POST /api/v1/deals/<id>/lose/ — отказ с причиной и пояснением."""

    @extend_schema(operation_id="deals_lose", summary="Закрыть отказом", tags=["crm"],
                   request=LossSerializer, responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = LossSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        reason, text = body.validated_data["reason"], body.validated_data["text"]
        return Response(_card(_rules(lambda: lose(self.staff(), deal_id, reason, text))))


class DealOwnerView(DealView):
    """POST /api/v1/deals/<id>/owner/ — новый ответственный."""

    @extend_schema(operation_id="deals_reassign", summary="Сменить ответственного", tags=["crm"],
                   request=OwnerSerializer, responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = OwnerSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        owner = body.validated_data["ownerId"]
        return Response(_card(_rules(lambda: reassign(self.staff(), deal_id, owner))))


class DealOwnersView(DealView):
    """GET /api/v1/deals/owners/ — кому можно поручить сделку."""

    @extend_schema(operation_id="deals_owners", summary="Ответственные", tags=["crm"],
                   responses=OpenApiResponse(description="id и fullName"))  # fmt: skip
    def get(self, request: Request) -> Response:
        owners = StaffMember.objects.filter(role__in=OWNER_ROLES, is_blocked=False)
        return Response([{"id": str(s.pk), "fullName": s.full_name}
                         for s in owners.order_by("full_name")])  # fmt: skip


class DealCompanyMatchView(DealView):
    """GET /api/v1/deals/<id>/company-match/ — компания Core с тем же ИНН, что у сделки.

    Свободного ввода нет: ищется только ИНН самой сделки и только точно. Это всё же оракул
    «есть ли компания с таким ИНН» (ИНН в сделку можно вписать любой), поэтому частота
    ограничена и каждый запрос — в журнал. ИНН юрлица (10 цифр) пишется в журнал, ИНН
    предпринимателя (12 цифр) — персональные данные, вместо него — вид ИНН.
    """

    throttle_classes = [DealCompanyMatchThrottle]

    def throttled(self, request: Request, wait: float | None) -> NoReturn:
        raise Throttled(wait, detail="Слишком много подсказок за час, попробуйте позже")

    @extend_schema(operation_id="deals_company_match", summary="Подсказка компании", tags=["crm"],
                   responses=OpenApiResponse(description="match: {id, name} или null"))  # fmt: skip
    def get(self, request: Request, deal_id: UUID) -> Response:
        deal = _rules(lambda: Deal.objects.get(pk=deal_id))
        found = company_match(deal)
        inn = deal.inn if len(deal.inn) == 10 else ("person" if deal.inn else "")
        with acting_as(self.staff()):
            record(AuditAction.DEAL_COMPANY_MATCHED, object_type="support.deal",
                   object_id=str(deal.pk), company_id=found.pk if found else None,
                   details={"inn": inn, "found": "yes" if found else "no"})  # fmt: skip
        return Response(
            {"match": None if found is None else {"id": str(found.pk), "name": found.name}}
        )


class CompanyLinkSerializer(serializers.Serializer[dict[str, Any]]):
    companyId = serializers.UUIDField(allow_null=True)


class DealCompanyView(DealView):
    """POST /api/v1/deals/<id>/company/ — связать сделку с компанией или снять связь."""

    @extend_schema(operation_id="deals_link_company", summary="Связать с компанией",
                   tags=["crm"], request=CompanyLinkSerializer,
                   responses=OpenApiResponse(description="Карточка"))  # fmt: skip
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = CompanyLinkSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        company = body.validated_data["companyId"]
        return Response(_card(_rules(lambda: link_company(self.staff(), deal_id, company))))


class DealCompanySummaryView(DealView):
    """GET /api/v1/deals/<id>/company-summary/ — сводка связанной компании.

    Менеджер продаж компаний не видит (``scope_for`` — ничего): это осознанное исключение,
    только для компании, которую человек связал со сделкой, и только эти поля. Без ленты
    действий и пользователей. Каждый показ — просмотр данных компании в журнале.
    """

    @extend_schema(operation_id="deals_company_summary", summary="Сводка компании",
                   tags=["crm"], responses=OpenApiResponse(
                       description="name, stage, activated, signal, openTickets, accountManager"))  # fmt: skip
    def get(self, request: Request, deal_id: UUID) -> Response:
        deal = _rules(lambda: Deal.objects.select_related("company").get(pk=deal_id))
        company = deal.company
        # ИНН компании в Core может смениться после привязки: тогда сводки нет.
        if company is None or company.removed_at is not None or company.inn != deal.inn:
            raise Http404
        now = timezone.now()
        row = company_row(company, now)
        manager = (
            CompanyAssignment.objects.filter(company_id=company.pk, starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .select_related("operator")
            .first()
        )
        with acting_as(self.staff()):
            record(AuditAction.COMPANY_VIEWED, company_id=company.pk,
                   object_type="deal_company_summary", object_id=str(deal.pk))  # fmt: skip
        stage = row["stage"]
        return Response({
            "id": str(company.pk), "name": company.name, "stage": stage,
            "activated": stage is not None and stage >= Stage.ACTIVATED,
            "signal": row["signal"], "openTickets": row["openTickets"],
            "accountManager": manager.operator.full_name if manager else None,
        })  # fmt: skip


def _task(task: DealTask) -> dict[str, Any]:
    return {"id": str(task.pk), "dealId": str(task.deal_id), "text": task.text,
            "dueDate": task.due_date, "doneAt": task.done_at}  # fmt: skip


class NewTaskSerializer(serializers.Serializer[dict[str, Any]]):
    text = serializers.CharField(max_length=TASK_TEXT_MAX)
    dueDate = serializers.DateField()


class TaskDoneSerializer(serializers.Serializer[dict[str, Any]]):
    done = serializers.BooleanField()


def _today() -> date:
    return timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone)


class DealTasksView(DealView):
    """GET и POST /api/v1/deals/<id>/tasks/ — задачи сделки и новая задача."""

    @extend_schema(operation_id="deals_tasks", summary="Задачи сделки", tags=["crm"],
                   responses=OpenApiResponse(description="id, dealId, text, dueDate, doneAt"))  # fmt: skip
    def get(self, request: Request, deal_id: UUID) -> Response:
        deal = _rules(lambda: Deal.objects.get(pk=deal_id))
        rows = [_task(task) for task in deal.tasks.all()]
        # В тексте задачи может быть что угодно: показ пишется в журнал, как карточка.
        with acting_as(self.staff()):
            record(AuditAction.DEAL_VIEWED, object_type="support.deal", object_id=str(deal.pk),
                   details={"part": "tasks", "count": len(rows)})  # fmt: skip
        return Response(rows)

    @extend_schema(operation_id="deals_task_add", summary="Новая задача", tags=["crm"],
                   request=NewTaskSerializer,
                   responses={201: OpenApiResponse(description="Задача")})  # fmt: skip
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = NewTaskSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        text, due = body.validated_data["text"], body.validated_data["dueDate"]
        try:
            task = add_task(self.staff(), deal_id, text, due, _today())
        except DealClosedError as error:
            raise Conflict(str(error)) from None
        except DealRuleError as error:
            raise ValidationError({"detail": str(error)}) from None
        except Deal.DoesNotExist:
            raise Http404 from None
        return Response(_task(task), status=status.HTTP_201_CREATED)


class DealTaskDoneView(DealView):
    """POST /api/v1/deals/tasks/<task_id>/done/ — выполнена или снова в работе."""

    @extend_schema(operation_id="deals_task_done", summary="Отметить задачу", tags=["crm"],
                   request=TaskDoneSerializer, responses=OpenApiResponse(description="Задача"))  # fmt: skip
    def post(self, request: Request, task_id: UUID) -> Response:
        body = TaskDoneSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        done = body.validated_data["done"]
        try:
            task = set_task_done(self.staff(), task_id, done, timezone.now())
        except DealClosedError as error:
            raise Conflict(str(error)) from None
        except DealTask.DoesNotExist:
            raise Http404 from None
        return Response(_task(task))


class MyDealTasksView(DealView):
    """GET /api/v1/deals/tasks/ — невыполненные задачи по моим открытым сделкам, по сроку."""

    @extend_schema(operation_id="deals_my_tasks", summary="Мои задачи", tags=["crm"],
                   responses=OpenApiResponse(description="Задачи с номером и названием сделки"))  # fmt: skip
    def get(self, request: Request) -> Response:
        tasks = open_tasks().filter(deal__owner=self.staff()).select_related("deal")
        rows = [
            _task(task) | {"deal": {"number": task.deal.number, "title": task.deal.title,
                                    "pipeline": task.deal.pipeline, "stage": task.deal.stage}}
            for task in tasks.order_by("due_date", "created_at")
        ]  # fmt: skip
        with acting_as(self.staff()):
            record(AuditAction.DEALS_VIEWED, object_type="support.deal",
                   details={"view": "tasks", "count": len(rows)})  # fmt: skip
        return Response(rows)


class AnalyticsQuery(serializers.Serializer[dict[str, Any]]):
    pipeline = serializers.ChoiceField(choices=[p.value for p in Pipeline])
    period = serializers.ChoiceField(choices=[p.value for p in Period], default=Period.MONTH.value)
    date = serializers.DateField(required=False)


class DealAnalyticsView(DealView):
    """GET /api/v1/deals/analytics/?pipeline=&period=&date= — когорта сделок за период.

    Только сводные числа и имена ответственных, без контактов и ИНН: в журнал не пишется.
    """

    @extend_schema(operation_id="deals_analytics", summary="Аналитика продаж", tags=["crm"],
                   parameters=[AnalyticsQuery],
                   responses=OpenApiResponse(description="Итоги, стадии, причины, менеджеры"))  # fmt: skip
    def get(self, request: Request) -> Response:
        query = AnalyticsQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        day = params.get("date") or _today()
        result = sales_analytics(
            Pipeline(params["pipeline"]), Period(params["period"]), day, timezone.now()
        )
        return Response(result)


class FromApplicationSerializer(serializers.Serializer[dict[str, Any]]):
    ownerId = serializers.UUIDField(required=False)


class DealFromApplicationView(DealView):
    """POST /api/v1/applications/<id>/deal/ — сделка Workspace из заявки (#212).

    Только руководитель (он видит и заявки, и продажи); модуль выключен — 404, как у всей CRM.
    """

    @extend_schema(operation_id="deals_from_application", summary="Сделка из заявки",
                   description="Руководитель. Одна сделка на заявку; из спама, дубля и отказа — "
                   "409. Ответственный — sales или lead, по умолчанию автор.",
                   tags=["crm"], request=FromApplicationSerializer,
                   responses={201: OpenApiResponse(description="Карточка сделки")})  # fmt: skip
    def post(self, request: Request, application_id: UUID) -> Response:
        body = FromApplicationSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        owner = body.validated_data.get("ownerId")
        deal = _rules(lambda: deal_from_application(self.staff(), application_id, owner))
        return Response(_card(deal), status=status.HTTP_201_CREATED)
