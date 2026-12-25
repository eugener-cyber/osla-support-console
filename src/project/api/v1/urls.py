"""Версия API v1: схема OpenAPI. Маршруты доменного приложения добавляются здесь."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from support.api.applications import (
    ApplicationAssigneesView,
    ApplicationAssigneeView,
    ApplicationCompaniesView,
    ApplicationContactView,
    ApplicationCounterView,
    ApplicationLinkView,
    ApplicationStatusView,
    ApplicationsView,
    ApplicationView,
)
from support.api.audit import AuditChainView, AuditEntriesView, AuditViewView
from support.api.auth import MeView
from support.api.client_tickets import (
    ClientRatingView,
    ClientReplyView,
    ClientTicketsView,
    ClientTicketView,
)
from support.api.company_permissions import CompanyPermissionsView
from support.api.contacts import CompanyContactsView, CompanyNotesView
from support.api.dashboard import DashboardView
from support.api.deals import (
    DealAnalyticsView,
    DealCompanyMatchView,
    DealCompanySummaryView,
    DealCompanyView,
    DealContactView,
    DealDetailView,
    DealFromApplicationView,
    DealListView,
    DealLoseView,
    DealOwnersView,
    DealOwnerView,
    DealStageView,
    DealTaskDoneView,
    DealTasksView,
    MyDealTasksView,
)
from support.api.escalations import (
    CompanyEscalationsView,
    EngineersView,
    EscalationCloseView,
    EscalationExtendView,
)
from support.api.feed import UserFeedView
from support.api.feedback import (
    FeedbackAttentionView,
    FeedbackCommentsView,
    FeedbackListView,
    FeedbackScreenshotView,
    FeedbackView,
)
from support.api.incidents import (
    ActiveIncidentsView,
    ClientActiveIncidentsView,
    IncidentCancelView,
    IncidentResolveView,
    IncidentsView,
    IncidentUpdatesView,
    IncidentView,
)
from support.api.kb import KbArticleView, KbImageView, KbListView
from support.api.macros import (
    MacroArchiveView,
    MacroDetailView,
    MacroHistoryView,
    MacroListView,
    MacroRestoreView,
)
from support.api.modules import ModuleListView, ModuleView
from support.api.portfolio import CompanyCardView, CompanyOptionsView, PortfolioView
from support.api.problems import ProblemNotifyView, ProblemsView, ProblemView
from support.api.routing_rules import TicketRoutingView
from support.api.sections import SectionsView, SectionView
from support.api.staff import StaffBlockView, StaffListView, StaffUnblockView, StaffView
from support.api.staffing import (
    AssignmentsView,
    ManagersView,
    SpecialistsView,
    SubstitutionEndView,
    SubstitutionsView,
)
from support.api.stages import CompanyStageView
from support.api.tickets import (
    TicketAssigneesView,
    TicketAssigneeView,
    TicketBulkView,
    TicketDetailView,
    TicketIncidentView,
    TicketKbSuggestionsView,
    TicketProblemView,
    TicketQueueView,
    TicketReplyView,
    TicketSectionView,
    TicketTransferView,
    TicketUnmergeView,
)
from support.api.work_hours import WorkHoursNowView, WorkHoursView

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("me/", MeView.as_view(), name="me"),
    path("audit/entries/", AuditEntriesView.as_view(), name="audit-entries"),
    path("audit/view/", AuditViewView.as_view(), name="audit-view"),
    path("audit/chain/", AuditChainView.as_view(), name="audit-chain"),
    path("staff/", StaffListView.as_view(), name="staff"),
    path("staff/<uuid:staff_id>/", StaffView.as_view(), name="staff-member"),
    path("staff/<uuid:staff_id>/block/", StaffBlockView.as_view(), name="staff-block"),
    path("staff/<uuid:staff_id>/unblock/", StaffUnblockView.as_view(), name="staff-unblock"),
    path("staffing/managers/", ManagersView.as_view(), name="staffing-managers"),
    path("staffing/engineers/", EngineersView.as_view(), name="staffing-engineers"),
    path("staffing/specialists/", SpecialistsView.as_view(), name="staffing-specialists"),
    path(
        "companies/<uuid:company_id>/escalations/",
        CompanyEscalationsView.as_view(),
        name="company-escalations",
    ),
    path(
        "escalations/<uuid:escalation_id>/extend/",
        EscalationExtendView.as_view(),
        name="escalation-extend",
    ),
    path(
        "escalations/<uuid:escalation_id>/close/",
        EscalationCloseView.as_view(),
        name="escalation-close",
    ),
    path("assignments/", AssignmentsView.as_view(), name="assignments"),
    path("substitutions/", SubstitutionsView.as_view(), name="substitutions"),
    path(
        "substitutions/<uuid:substitution_id>/end/",
        SubstitutionEndView.as_view(),
        name="substitution-end",
    ),
    path("portfolio/", PortfolioView.as_view(), name="portfolio"),
    path("companies/", CompanyOptionsView.as_view(), name="company-options"),
    path("kb/", KbListView.as_view(), name="kb-list"),
    path("kb/images/<str:name>", KbImageView.as_view(), name="kb-image"),
    path("kb/<str:article_id>/", KbArticleView.as_view(), name="kb-article"),
    path("modules/", ModuleListView.as_view(), name="modules"),
    path("deals/", DealListView.as_view(), name="deals"),
    path("deals/owners/", DealOwnersView.as_view(), name="deal-owners"),
    path("deals/tasks/", MyDealTasksView.as_view(), name="deal-my-tasks"),
    path("deals/analytics/", DealAnalyticsView.as_view(), name="deal-analytics"),
    path(
        "applications/<uuid:application_id>/deal/",
        DealFromApplicationView.as_view(),
        name="deal-from-application",
    ),
    path("deals/tasks/<uuid:task_id>/done/", DealTaskDoneView.as_view(), name="deal-task-done"),
    path("deals/<uuid:deal_id>/tasks/", DealTasksView.as_view(), name="deal-tasks"),
    path("deals/<uuid:deal_id>/", DealDetailView.as_view(), name="deal"),
    path("deals/<uuid:deal_id>/contact/", DealContactView.as_view(), name="deal-contact"),
    path("deals/<uuid:deal_id>/stage/", DealStageView.as_view(), name="deal-stage"),
    path("deals/<uuid:deal_id>/lose/", DealLoseView.as_view(), name="deal-lose"),
    path("deals/<uuid:deal_id>/owner/", DealOwnerView.as_view(), name="deal-owner"),
    path("deals/<uuid:deal_id>/company/", DealCompanyView.as_view(), name="deal-company"),
    path(
        "deals/<uuid:deal_id>/company-match/",
        DealCompanyMatchView.as_view(),
        name="deal-company-match",
    ),
    path(
        "deals/<uuid:deal_id>/company-summary/",
        DealCompanySummaryView.as_view(),
        name="deal-company-summary",
    ),
    path("macros/", MacroListView.as_view(), name="macros"),
    path("macros/<uuid:macro_id>/", MacroDetailView.as_view(), name="macro"),
    path("macros/<uuid:macro_id>/archive/", MacroArchiveView.as_view(), name="macro-archive"),
    path("macros/<uuid:macro_id>/history/", MacroHistoryView.as_view(), name="macro-history"),
    path("macros/<uuid:macro_id>/restore/", MacroRestoreView.as_view(), name="macro-restore"),
    path("modules/<str:key>/", ModuleView.as_view(), name="module"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("work-hours/", WorkHoursView.as_view(), name="work-hours"),
    path("ticket-routing/", TicketRoutingView.as_view(), name="ticket-routing"),
    path("work-hours/now/", WorkHoursNowView.as_view(), name="work-hours-now"),
    path("companies/<uuid:company_id>/", CompanyCardView.as_view(), name="company-card"),
    path("tickets/", TicketQueueView.as_view(), name="tickets"),
    path("tickets/assignees/", TicketAssigneesView.as_view(), name="ticket-assignees"),
    path("tickets/bulk/", TicketBulkView.as_view(), name="tickets-bulk"),
    path("tickets/<uuid:ticket_id>/", TicketDetailView.as_view(), name="ticket"),
    path(
        "tickets/<uuid:ticket_id>/assignee/", TicketAssigneeView.as_view(), name="ticket-assignee"
    ),
    path("tickets/<uuid:ticket_id>/reply/", TicketReplyView.as_view(), name="ticket-reply"),
    path("tickets/<uuid:ticket_id>/section/", TicketSectionView.as_view(), name="ticket-section"),
    path(
        "tickets/<uuid:ticket_id>/transfer/", TicketTransferView.as_view(), name="ticket-transfer"
    ),
    path("tickets/<uuid:ticket_id>/problem/", TicketProblemView.as_view(), name="ticket-problem"),
    path(
        "tickets/<uuid:ticket_id>/incident/", TicketIncidentView.as_view(), name="ticket-incident"
    ),
    path("tickets/<uuid:ticket_id>/unmerge/", TicketUnmergeView.as_view(), name="ticket-unmerge"),
    path("incidents/", IncidentsView.as_view(), name="incidents"),
    path("incidents/active/", ActiveIncidentsView.as_view(), name="incidents-active"),
    path("incidents/<uuid:incident_id>/", IncidentView.as_view(), name="incident"),
    path(
        "incidents/<uuid:incident_id>/updates/",
        IncidentUpdatesView.as_view(),
        name="incident-updates",
    ),
    path(
        "incidents/<uuid:incident_id>/resolve/",
        IncidentResolveView.as_view(),
        name="incident-resolve",
    ),
    path(
        "incidents/<uuid:incident_id>/cancel/",
        IncidentCancelView.as_view(),
        name="incident-cancel",
    ),
    path("problems/", ProblemsView.as_view(), name="problems"),
    path("problems/<uuid:problem_id>/", ProblemView.as_view(), name="problem"),
    path("problems/<uuid:problem_id>/notify/", ProblemNotifyView.as_view(), name="problem-notify"),
    path("product-sections/", SectionsView.as_view(), name="product-sections"),
    path("product-sections/<str:code>/", SectionView.as_view(), name="product-section"),
    path(
        "tickets/<uuid:ticket_id>/kb-suggestions/",
        TicketKbSuggestionsView.as_view(),
        name="ticket-kb-suggestions",
    ),
    path(
        "companies/<uuid:company_id>/permissions/",
        CompanyPermissionsView.as_view(),
        name="company-permissions",
    ),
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
    path("applications/", ApplicationsView.as_view(), name="applications"),
    path(
        "applications/counter/",
        ApplicationCounterView.as_view(),
        name="application-counter",
    ),
    path(
        "applications/assignees/",
        ApplicationAssigneesView.as_view(),
        name="application-assignees",
    ),
    path("applications/<uuid:application_id>/", ApplicationView.as_view(), name="application"),
    path(
        "applications/<uuid:application_id>/companies/",
        ApplicationCompaniesView.as_view(),
        name="application-companies",
    ),
    path(
        "applications/<uuid:application_id>/link/",
        ApplicationLinkView.as_view(),
        name="application-link",
    ),
    path(
        "applications/<uuid:application_id>/contacts/",
        ApplicationContactView.as_view(),
        name="application-contacts",
    ),
    path(
        "applications/<uuid:application_id>/status/",
        ApplicationStatusView.as_view(),
        name="application-status",
    ),
    path(
        "applications/<uuid:application_id>/assignee/",
        ApplicationAssigneeView.as_view(),
        name="application-assignee",
    ),
    path("feedback/", FeedbackListView.as_view(), name="feedback"),
    path("feedback/attention/", FeedbackAttentionView.as_view(), name="feedback-attention"),
    path("feedback/<uuid:feedback_id>/", FeedbackView.as_view(), name="feedback-item"),
    path(
        "feedback/<uuid:feedback_id>/comments/",
        FeedbackCommentsView.as_view(),
        name="feedback-comments",
    ),
    path(
        "feedback/<uuid:feedback_id>/screenshot/",
        FeedbackScreenshotView.as_view(),
        name="feedback-screenshot",
    ),
    path("client/tickets/", ClientTicketsView.as_view(), name="client-tickets"),
    path(
        "client/incidents/active/",
        ClientActiveIncidentsView.as_view(),
        name="client-incidents-active",
    ),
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
