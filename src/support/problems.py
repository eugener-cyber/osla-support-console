"""Проблемы продукта (#226, ADR-0020): заведение и правка.

Права по роли проверяет API; здесь — кто правит текст и статус, и запись под блокировкой строки.
Привязка обращений — в ``support.tickets`` (``link_problem``, ``unlink_problem``).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import transaction

from support.models import Problem, ProductSection, StaffMember
from support.services.tickets import ProblemStatus, TicketRuleError, check_problem_transition


def section_by_code(
    code: str | None, current: ProductSection | None = None
) -> ProductSection | None:
    """Раздел по коду: скрытый подходит, только если он уже стоит (``current``)."""
    if code is None:
        return None
    section = ProductSection.objects.filter(code=code).first()
    if section is None or (not section.active and section != current):
        raise TicketRuleError("Такого раздела нет или он скрыт")
    return section


def create_problem(
    staff: StaffMember,
    title: str,
    description: str = "",
    section: str | None = None,
    dev_task: str = "",
) -> Problem:
    """Завести проблему. Текст — без данных клиентов: его видят сотрудники всех компаний."""
    with transaction.atomic():
        problem = Problem(
            title=title,
            description=description,
            section=section_by_code(section),
            dev_task=dev_task,
            author=staff,
        )
        problem.save()
        return problem


def change_problem(problem_id: UUID, staff: StaffMember, changes: dict[str, Any]) -> Problem:
    """Правка проблемы. Текст правят автор и руководитель, статус — только руководитель.

    ``changes`` — подмножество ``title``, ``description``, ``section``, ``devTask``, ``status``.
    Правка, которая ничего не меняет, не сохраняется и в журнал не пишется; тот же статус —
    не переход.
    """
    lead = staff.role == "lead"
    with transaction.atomic():
        problem = Problem.objects.select_for_update(no_key=True).get(id=problem_id)
        if problem.status == ProblemStatus.CLOSED:
            raise TicketRuleError("Проблема закрыта: правок нет")
        text = changes.keys() & {"title", "description", "section", "devTask"}
        if text and not (lead or problem.author_id == staff.id):
            raise PermissionError("Текст проблемы правят автор и руководитель")
        before = _snapshot(problem)
        if "status" in changes and changes["status"] != problem.status:
            if not lead:
                raise PermissionError("Статус проблемы меняет руководитель")
            check_problem_transition(
                ProblemStatus(problem.status), ProblemStatus(changes["status"])
            )
            problem.status = changes["status"]
        if "title" in changes:
            problem.title = changes["title"]
        if "description" in changes:
            problem.description = changes["description"]
        if "devTask" in changes:
            problem.dev_task = changes["devTask"]
        if "section" in changes:
            problem.section = section_by_code(changes["section"], problem.section)
        if _snapshot(problem) != before:
            problem.save()
        return problem


def _snapshot(problem: Problem) -> tuple[Any, ...]:
    return (
        problem.status, problem.title, problem.description, problem.dev_task, problem.section_id,
    )  # fmt: skip
