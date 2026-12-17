"""Версия API v1: схема OpenAPI. Маршруты доменного приложения добавляются здесь."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from support.api.audit import AuditEntriesView
from support.api.tickets import TicketDetailView, TicketQueueView, TicketReplyView

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("audit/entries/", AuditEntriesView.as_view(), name="audit-entries"),
    path("tickets/", TicketQueueView.as_view(), name="tickets"),
    path("tickets/<uuid:ticket_id>/", TicketDetailView.as_view(), name="ticket"),
    path("tickets/<uuid:ticket_id>/reply/", TicketReplyView.as_view(), name="ticket-reply"),
]
