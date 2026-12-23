"""Журнал и уведомления рассылки во все затронутые обращения (проблемы #226, инциденты #249).

Как при штатном ответе и смене статуса: у каждой компании — свои записи с ``company_id``, текст
ответа в журнал не пишется. Уведомления уходят после фиксации транзакции.
"""

from __future__ import annotations

from collections.abc import Sequence

from support import tickets
from support.audit import record
from support.models import AuditAction, Ticket, TicketMessage
from support.notifications.tasks import Kind, notify_after_commit


def journal_delivery(messages: Sequence[TicketMessage], resolved: bool) -> None:
    """``TICKET_REPLIED`` на каждый ответ и, если обращения решены, ``TICKET_CHANGED``."""
    companies = dict(
        Ticket.objects.filter(id__in=[m.ticket_id for m in messages]).values_list(
            "id", "company_id"
        )
    )
    for message in messages:
        notify_after_commit(Kind.REPLY, message.id)
        company_id = companies[message.ticket_id]
        record(
            AuditAction.TICKET_REPLIED,
            company_id=company_id,
            object_type="support.ticket",
            object_id=str(message.ticket_id),
            details={"message": str(message.id)},
        )
        if resolved:
            record(
                AuditAction.TICKET_CHANGED,
                company_id=company_id,
                object_type="support.ticket",
                object_id=str(message.ticket_id),
                details={"status": "resolved", "closeReason": tickets.FIXED_REASON},
            )
