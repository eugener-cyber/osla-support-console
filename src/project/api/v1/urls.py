"""Версия API v1: схема OpenAPI. Маршруты доменного приложения добавляются здесь."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from support.api.audit import AuditEntriesView
from support.api.auth import MeView
from support.api.client_tickets import (
    ClientRatingView,
    ClientReplyView,
    ClientTicketsView,
    ClientTicketView,
)
from support.api.contacts import CompanyContactsView, CompanyNotesView
from support.api.dashboard import DashboardView
from support.api.feed import UserFeedView
from support.api.portfolio import CompanyCardView, PortfolioView
from support.api.stages import CompanyStageView
from support.api.tickets import TicketDetailView, TicketQueueView, TicketReplyView

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("me/", MeView.as_view(), name="me"),
    path("audit/entries/", AuditEntriesView.as_view(), name="audit-entries"),
    path("portfolio/", PortfolioView.as_view(), name="portfolio"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("companies/<uuid:company_id>/", CompanyCardView.as_view(), name="company-card"),
    path("tickets/", TicketQueueView.as_view(), name="tickets"),
    path("tickets/<uuid:ticket_id>/", TicketDetailView.as_view(), name="ticket"),
    path("tickets/<uuid:ticket_id>/reply/", TicketReplyView.as_view(), name="ticket-reply"),
    path(
        "companies/<uuid:company_id>/contacts/",
        CompanyContactsView.as_view(),
        name="company-contacts",
    ),
    path("companies/<uuid:company_id>/notes/", CompanyNotesView.as_view(), name="company-notes"),
    path(
        "companies/<uuid:company_id>/users/<uuid:user_id>/feed/",
        UserFeedView.as_view(),
        name="user-feed",
    ),
    path(
        "companies/<uuid:company_id>/stages/<int:number>/",
        CompanyStageView.as_view(),
        name="company-stage",
    ),
    path("client/tickets/", ClientTicketsView.as_view(), name="client-tickets"),
    path("client/tickets/<uuid:ticket_id>/", ClientTicketView.as_view(), name="client-ticket"),
    path(
        "client/tickets/<uuid:ticket_id>/reply/",
        ClientReplyView.as_view(),
        name="client-ticket-reply",
    ),
    path(
        "client/tickets/<uuid:ticket_id>/rating/",
        ClientRatingView.as_view(),
        name="client-ticket-rating",
    ),
]
