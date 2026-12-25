"""Модели консоли поддержки."""

from support.models.applications import Application, ApplicationEvent
from support.models.audit import AuditAction, AuditEntry
from support.models.calendar import CalendarDayCopy, CalendarYear
from support.models.contacts import ContactEntry
from support.models.core import ClientCompany, ClientUser, CompanyMembership
from support.models.deals import Deal, DealEvent, DealTask
from support.models.events import ProcessedEvent, ProductEvent
from support.models.feedback import (
    Feedback,
    FeedbackEvent,
    FeedbackKind,
    FeedbackPriority,
    FeedbackScreenshot,
    FeedbackStatus,
)
from support.models.funnel import CompanyStage, CompanyUserActivity, FunnelCursor
from support.models.kb import KbArticle, KbImage, KbSource
from support.models.macros import Macro, MacroOp, MacroVersion
from support.models.modules import ConsoleModule, ModuleKey
from support.models.routing import TicketRoutingChange
from support.models.staff import (
    CompanyAssignment,
    Escalation,
    JournaledModel,
    StaffMember,
    Substitution,
)
from support.models.tickets import (
    Incident,
    IncidentUpdate,
    Problem,
    ProductSection,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.models.work_hours import WorkHoursChange

__all__ = (
    "Application",
    "ApplicationEvent",
    "AuditAction",
    "AuditEntry",
    "CalendarDayCopy",
    "CalendarYear",
    "ClientCompany",
    "ClientUser",
    "CompanyAssignment",
    "CompanyMembership",
    "CompanyStage",
    "CompanyUserActivity",
    "ContactEntry",
    "Deal",
    "DealEvent",
    "DealTask",
    "Escalation",
    "Feedback",
    "FeedbackEvent",
    "FeedbackKind",
    "FeedbackPriority",
    "FeedbackScreenshot",
    "FeedbackStatus",
    "FunnelCursor",
    "JournaledModel",
    "KbArticle",
    "KbImage",
    "KbSource",
    "Macro",
    "MacroOp",
    "MacroVersion",
    "ConsoleModule",
    "ModuleKey",
    "Incident",
    "IncidentUpdate",
    "Problem",
    "ProcessedEvent",
    "ProductEvent",
    "StaffMember",
    "Substitution",
    "ProductSection",
    "Ticket",
    "TicketEvent",
    "TicketMessage",
    "TicketRoutingChange",
    "WorkHoursChange",
)
