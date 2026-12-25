"""Показатели качества дашборда по истории обращений (#227, ADR-0013, дополнение).

Чистые функции над фактами: загрузка — в ``support.dashboard``. Всё, что опирается на историю,
считается, только если история покрывает период целиком; иначе показатель ``None`` («—» на
экране с подсказкой «нет истории за период»).

- **Время до решения** — медиана рабочих минут от создания до первого «→ Решено» у обращений,
  созданных после начала истории и впервые решённых в периоде.
- **Передано специалистам** — из созданных в периоде: побывавшие в «Ждём специалиста» или
  привязанные к проблеме либо к инциденту.
- **Повторные открытия** — из решённых в периоде: открытые снова после этого решения.
- **Очередь** — открытые сейчас и на начало периода (восстановлено по истории).
- **Частые разделы** — топ-5 по созданным в периоде, по текущему разделу; «Без раздела» отдельно.
- **Переведено в другую очередь** (#285, П6) — из созданных в периоде: перевод случился раньше
  первого «Решено» или «Закрыто».
- **Время до первой ценности** (#243) — медиана минут по часам от «Пространство готово» до
  «Первая ценность» у компаний, дошедших до неё в периоде. От истории обращений не зависит.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from support.services.dashboard import Period, median
from support.services.funnel import Stage
from support.services.tickets import FINAL_STATUSES, TicketStatus

_FINAL = frozenset(status.value for status in FINAL_STATUSES)
_RESOLVED = TicketStatus.RESOLVED.value
_WAITING_STAFF = TicketStatus.WAITING_STAFF.value
TOP_SECTIONS = 5
# Привязка к проблеме (#226) или к инциденту SEV (#249) — тоже «передано специалистам».
_LINKS = frozenset({"problem", "incident"})


@dataclass(frozen=True, slots=True)
class Change:
    """Событие истории обращения: когда, что, было и стало."""

    at: datetime
    kind: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class TicketHistory:
    """Факты обращения для показателей; ``changes`` — по времени."""

    created_at: datetime
    status: str
    section: tuple[str, str] | None
    changes: Sequence[Change] = field(default_factory=tuple)
    type: str = ""

    def statuses(self) -> list[Change]:
        return [change for change in self.changes if change.kind == "status"]

    def status_at(self, moment: datetime) -> str:
        """Статус на момент ``moment`` по истории: последнее «стало» до него, иначе — «было»
        первого события после, а без событий — текущий."""
        before = [c for c in self.statuses() if c.at <= moment]
        if before:
            return before[-1].after
        after = [c for c in self.statuses() if c.at > moment]
        return after[0].before if after else self.status


def _rate(count: int, total: int) -> dict[str, int]:
    return {"count": count, "total": total}


def quality(
    tickets: Sequence[TicketHistory],
    period: Period,
    history_since: datetime | None,
    minutes: Callable[[datetime, datetime], int | None],
) -> dict[str, Any]:
    """Блок ``quality`` дашборда. ``minutes`` — рабочие минуты между моментами или ``None``,
    если календаря нет: такое обращение в медиану не входит."""
    created = [t for t in tickets if t.created_at in period]
    sections = Counter(t.section for t in created if t.section is not None)
    top = sorted(sections.items(), key=lambda item: (-item[1], item[0][1], item[0][0]))
    body: dict[str, Any] = {
        "historySince": history_since.isoformat() if history_since else None,
        "backlogNow": sum(t.status not in _FINAL for t in tickets),
        "sections": [
            {"code": code, "name": name, "count": count}
            for (code, name), count in top[:TOP_SECTIONS]
        ],
        "noSection": sum(t.section is None for t in created),
        "resolutionMedianMinutes": None,
        "handedOver": None,
        "reopened": None,
        "backlogAtStart": None,
    }
    if history_since is None or history_since > period.since:
        return body  # история не покрывает период: показатели по ней — «—»
    durations = []
    resolved_total = reopened = 0
    for ticket in tickets:
        statuses = ticket.statuses()
        resolutions = [c for c in statuses if c.after == _RESOLVED]
        if resolutions and resolutions[0].at in period and ticket.created_at > history_since:
            spent = minutes(ticket.created_at, resolutions[0].at)
            if spent is not None:
                durations.append(spent)
        in_period = [c for c in resolutions if c.at in period]
        if in_period:
            resolved_total += 1
            reopened += any(
                c.at > in_period[0].at and c.before in _FINAL and c.after not in _FINAL
                for c in statuses
            )
    handed = sum(
        any(
            (c.kind == "status" and c.after == _WAITING_STAFF)
            or (c.kind in _LINKS and c.after != "")
            for c in t.changes
        )
        for t in created
    )
    body |= {
        "resolutionMedianMinutes": median(durations),
        "handedOver": _rate(handed, len(created)),
        "reopened": _rate(reopened, resolved_total),
        "backlogAtStart": sum(
            t.created_at <= period.since and t.status_at(period.since) not in _FINAL
            for t in tickets
        ),
    }
    return body


def transfers(
    tickets: Sequence[TicketHistory], period: Period, history_since: datetime | None
) -> dict[str, Any]:
    """Доля обращений, чья тема оказалась не той очереди. Считается по созданным в периоде и не
    раньше ``history_since`` — момента, с которого переводы попадают в историю; ``since`` в
    ответе — если он внутри периода. Разбивка — по первому переводу и типу, который выбрал
    пользователь."""
    cohort = [
        t for t in tickets
        if history_since is not None and t.created_at in period and t.created_at >= history_since
    ]  # fmt: skip
    rows: Counter[tuple[str, str, str]] = Counter()
    for ticket in cohort:
        for change in ticket.changes:
            if change.kind == "status" and change.after in _FINAL:
                break
            if change.kind == "queue":
                types = [c.before for c in ticket.changes if c.kind == "type"]
                chosen = types[0] if types else ticket.type
                rows[chosen, change.before, change.after] += 1
                break
    partial = history_since is not None and history_since > period.since
    return {
        "since": history_since.isoformat() if history_since and partial else None,
        "count": rows.total(),
        "total": len(cohort),
        "rows": [
            {"type": kind, "from": before, "to": after, "count": count}
            for (kind, before, after), count in sorted(
                rows.items(), key=lambda item: (-item[1], item[0])
            )
        ],
    }


def handled(tickets: Iterable[TicketHistory], period: Period) -> tuple[Counter[str], Counter[str]]:
    """Сколько разных обращений сотрудник получил и сколько перевели от него в другую очередь;
    ключ — код сотрудника из истории. Перевод пишет «очередь», следом «исполнитель»."""
    received: Counter[str] = Counter()
    moved: Counter[str] = Counter()
    for ticket in tickets:
        got, lost = set(), set()
        transferring = False
        for change in ticket.changes:
            if change.kind == "queue":
                transferring = True
            elif change.kind == "assignee":
                if change.at in period:
                    if change.after != change.before:
                        got.add(change.after)
                    if transferring:
                        lost.add(change.before)
                transferring = False
        received.update(got - {""})
        moved.update(lost - {""})
    return received, moved


def time_to_first_value(
    dates: Iterable[Mapping[Stage, datetime]], period: Period
) -> dict[str, Any]:
    """Медиана минут от «Пространство готово» до «Первая ценность» по компаниям, дошедшим до
    неё в периоде. Минуты по часам: это время клиента, а не норматив поддержки. Компания с
    «Первой ценностью» раньше «Пространства готово» — ошибка данных, в когорту не входит."""
    durations = []
    for stages in dates:
        ready, value = stages.get(Stage.SPACE_READY), stages.get(Stage.FIRST_VALUE)
        if ready is not None and value is not None and value in period and value >= ready:
            durations.append(int((value - ready).total_seconds() // 60))
    return {"medianMinutes": median(durations), "companies": len(durations)}
