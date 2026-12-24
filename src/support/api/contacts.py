"""Контакты компании: обращения и лента контактов, сообщение пользователю, заметка (WP8e).

Повторяет вызовы фронта ``getCompanyContacts``, ``contactUser`` и ``addNote``. Компания —
по области видимости (чужая — 404), адресат — участник этой компании по копии Core. Каждое
чтение и запись — в журнал доступа, без текста.
"""

from __future__ import annotations

from typing import Any, NoReturn
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_field, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.throttles import ContactMessageThrottle, post_only
from support.audit import acting_as, record
from support.models import AuditAction, ClientUser, ContactEntry, StaffMember, Ticket
from support.notifications.tasks import Kind, notify_after_commit
from support.scope import ensure_visible, scope_for, visible_basis
from support.services.tickets import TicketStatus

MAX_TEXT = 10_000
SCENARIOS = ["employee_onboarding", "disk", "cde", "tasks", "messenger"]


class TicketSummarySerializer(serializers.Serializer[Ticket]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    subject = serializers.CharField()
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus])
    blocking = serializers.BooleanField()
    createdAt = serializers.DateTimeField(source="created_at")
    mergedInto = serializers.IntegerField(
        source="merged_into.number",
        allow_null=True,
        default=None,
        help_text="Номер основного обращения, если это объединённый дубль (#277)",
    )


class FollowUpSerializer(serializers.Serializer[Any]):
    step = serializers.CharField()
    doneAt = serializers.DateTimeField(allow_null=True)


class ContactEntrySerializer(serializers.Serializer[ContactEntry]):
    id = serializers.UUIDField()
    at = serializers.DateTimeField(source="created_at")
    author = serializers.CharField(source="author.full_name")
    channel = serializers.ChoiceField(choices=ContactEntry.Channel.values)
    recipient = serializers.CharField(source="recipient.full_name", allow_null=True)
    text = serializers.CharField()
    followUp = serializers.SerializerMethodField()

    @extend_schema_field(FollowUpSerializer(allow_null=True))
    def get_followUp(self, entry: ContactEntry) -> dict[str, Any] | None:
        if not entry.follow_up_step:
            return None
        return {
            "step": f"{entry.follow_up_scenario}: {entry.follow_up_step}",
            "doneAt": entry.follow_up_done_at,
        }


CompanyContactsSchema = inline_serializer(
    "CompanyContacts",
    {
        "tickets": TicketSummarySerializer(many=True),
        "entries": ContactEntrySerializer(many=True),
    },
)


class StepRefSerializer(serializers.Serializer[Any]):
    scenario = serializers.ChoiceField(choices=SCENARIOS)
    step = serializers.SlugField(max_length=64)


class ContactSerializer(serializers.Serializer[Any]):
    userId = serializers.UUIDField()
    text = serializers.CharField(max_length=MAX_TEXT)
    followUp = StepRefSerializer(required=False, allow_null=True)


class NoteSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(max_length=MAX_TEXT)


def _staff(request: Request) -> StaffMember:
    assert isinstance(request.user, StaffMember)  # IsActiveStaff по умолчанию (ADR-0002)
    return request.user


def _visible(request: Request, company_id: UUID) -> None:
    ensure_visible(scope_for(request.user, timezone.now()), company_id)


def _log(request: Request, action: AuditAction, company_id: UUID, **details: Any) -> None:
    with acting_as(request.user):
        record(action, company_id=company_id, details=details)


class CompanyContactsView(APIView):
    """GET и POST /api/v1/companies/{id}/contacts/."""

    def get_throttles(self) -> list[Any]:
        return post_only(self.request, ContactMessageThrottle)

    def throttled(self, request: Request, wait: float | None) -> NoReturn:
        raise Throttled(wait, detail="Слишком много писем пользователям за час, попробуйте позже")

    @extend_schema(
        operation_id="company_contacts",
        summary="Обращения и контакты компании",
        tags=["contacts"],
        responses=CompanyContactsSchema,
    )
    def get(self, request: Request, company_id: UUID) -> Response:
        basis = visible_basis(request.user, company_id, timezone.now())
        own_tickets = (
            Ticket.objects.filter(company_id=company_id)
            .select_related("merged_into")
            .order_by("-created_at")
        )
        entries = ContactEntry.objects.filter(company_id=company_id).select_related(
            "author", "recipient"
        )
        _log(request, AuditAction.CONTACTS_VIEWED, company_id, **basis)
        return Response(
            {
                "tickets": TicketSummarySerializer(own_tickets, many=True).data,  # type: ignore[arg-type]
                "entries": ContactEntrySerializer(entries, many=True).data,  # type: ignore[arg-type]
            }
        )

    @extend_schema(
        operation_id="company_contacts_create",
        summary="Написать пользователю",
        description="Уведомление в приложении OSLA и письмо; ответить пользователь может через "
        "обращение.",
        tags=["contacts"],
        request=ContactSerializer,
        responses={201: ContactEntrySerializer},
    )
    def post(self, request: Request, company_id: UUID) -> Response:
        _visible(request, company_id)
        body = ContactSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        recipient = ClientUser.objects.filter(
            id=data["userId"],
            removed_at__isnull=True,
            is_active=True,
            is_blocked=False,
            memberships__company_id=company_id,
            memberships__removed_at__isnull=True,
        ).first()
        if recipient is None:
            raise ValidationError({"userId": "Пользователь не состоит в этой компании"})
        step = data.get("followUp") or {}
        with transaction.atomic():
            entry = ContactEntry.objects.create(
                company_id=company_id,
                author=_staff(request),
                channel=ContactEntry.Channel.OPERATOR_MESSAGE,
                recipient=recipient,
                text=data["text"],
                follow_up_scenario=step.get("scenario", ""),
                follow_up_step=step.get("step", ""),
            )
            notify_after_commit(Kind.CONTACT, entry.id)
            _log(request, AuditAction.CONTACT_ADDED, company_id, contact=str(entry.id))
        return Response(ContactEntrySerializer(entry).data, status=status.HTTP_201_CREATED)


class CompanyNotesView(APIView):
    """POST /api/v1/companies/{id}/notes/ — заметка оператора, пользователю не уходит."""

    @extend_schema(
        operation_id="company_notes_create",
        summary="Добавить заметку",
        tags=["contacts"],
        request=NoteSerializer,
        responses={201: ContactEntrySerializer},
    )
    def post(self, request: Request, company_id: UUID) -> Response:
        _visible(request, company_id)
        body = NoteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        with transaction.atomic():
            entry = ContactEntry.objects.create(
                company_id=company_id,
                author=_staff(request),
                channel=ContactEntry.Channel.NOTE,
                text=body.validated_data["text"],
            )
            _log(request, AuditAction.CONTACT_ADDED, company_id, contact=str(entry.id))
        return Response(ContactEntrySerializer(entry).data, status=status.HTTP_201_CREATED)
