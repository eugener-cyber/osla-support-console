"""Выдуманные данные заглушки. Все совпадения с реальными компаниями и людьми случайны.

Идентификаторы детерминированы (uuid5 от имени), чтобы пропуска клиентов и ссылки в
docs/stand.md не менялись между перезапусками. Праздники 2026 года — по постановлению
Правительства РФ, приближённо; календарь 2027 года выдуман целиком.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Final
from uuid import NAMESPACE_URL, UUID, uuid5

CREATED: Final = "2026-11-02T07:00:00Z"
UPDATED: Final = "2026-12-01T07:00:00Z"


def uid(name: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"osla-stand:{name}")


def _organization(key: str, name: str, itn: str) -> dict[str, Any]:
    return {
        "id": str(uid(f"org:{key}")), "name": name, "legal_name": name, "itn": itn,
        "type": "OOO", "type_display": "ООО", "type_display_full": "Общество с ограниченной "
        "ответственностью", "bank_details": [], "is_counterparty": False, "email": "",
        "phone": None, "legal_address": None, "address": None, "iec": None, "psrn": None,
        "vat_type": "WITH_VAT", "tax_type": "OSN", "mdr_external_id": None,
        "mdr_sync_id": None, "mdr_sync_at": None,
    }  # fmt: skip


ORGANIZATIONS: Final = {
    o["id"]: o
    for o in (
        _organization("monolit", "ООО «СК Монолит»", "7701000001"),
        _organization("sever", "ООО «Стройнадзор Север»", "7802000008"),
        _organization("podryad", "ООО «Подряд Плюс»", "5003000008"),
    )
}


def _company(key: str, name: str, kind: str, organization: str | None) -> dict[str, Any]:
    return {
        "id": str(uid(f"company:{key}")), "api_client_id": None, "author_id": None,
        "name": name, "description": "", "type": kind, "email": "", "phone": "",
        "address": "", "representative": "",
        "main_organization_id": str(uid(f"org:{organization}")) if organization else None,
        "plugin": "base", "created_at": CREATED, "updated_at": UPDATED, "partners": [],
    }  # fmt: skip


COMPANIES: Final = {
    c["id"]: c
    for c in (
        _company("monolit", "СК Монолит", "CUSTOMER", "monolit"),
        _company("sever", "Стройнадзор Север", "CONSTRUCTION_CONTROL", "sever"),
        _company("podryad", "Подряд Плюс", "CONTRACTOR", "podryad"),
        _company("new", "Новая компания", "CUSTOMER", None),
    )
}


def _membership(user: str, company: str, kind: str = "USER") -> dict[str, Any]:
    c = COMPANIES[str(uid(f"company:{company}"))]
    return {
        "id": str(uid(f"member:{user}:{company}")), "company_id": c["id"],
        "company_plugin": "base", "api_client_id": None,
        "organization_id": c["main_organization_id"], "department_id": None, "post_id": None,
        "created_at": CREATED, "updated_at": UPDATED, "type": kind, "position": "",
        "is_contact_user": False, "is_approver": False, "has_full_access": kind == "USER",
        "company": {"id": c["id"], "name": c["name"], "plugin": "base"},
    }  # fmt: skip


def _user(
    key: str, last: str, first: str, companies: list[tuple[str, str]], **flags: bool
) -> dict[str, Any]:
    return {
        "id": str(uid(f"user:{key}")), "full_name": f"{last} {first}", "first_name": first,
        "last_name": last, "middle_name": "", "email": f"{key}@example.test", "phone": None,
        "is_active": flags.get("is_active", True), "is_blocked": flags.get("is_blocked", False),
        "is_staff": False, "is_superuser": False, "created_at": CREATED,
        "company_users": [_membership(key, company, kind) for company, kind in companies],
        "organization_users": [],
    }  # fmt: skip


USERS: Final = [
    _user("petrov", "Петров", "Пётр", [("monolit", "USER")]),
    _user("smirnova", "Смирнова", "Анна", [("monolit", "USER")]),
    _user("kuznetsov", "Кузнецов", "Илья", [("monolit", "PUBLIC_USER")]),
    _user("volkova", "Волкова", "Мария", [("monolit", "USER"), ("podryad", "USER")]),
    _user("orlov", "Орлов", "Денис", [("sever", "USER")]),
    _user("lebedeva", "Лебедева", "Ольга", [("sever", "USER")]),
    _user("sokolov", "Соколов", "Артём", [("podryad", "USER")]),
    _user("morozova", "Морозова", "Елена", [("podryad", "USER")]),
    _user("novikov", "Новиков", "Максим", [("new", "USER")]),
    _user("blocked", "Заблокированный", "Борис", [("monolit", "USER")], is_blocked=True),
    _user("inactive", "Неактивная", "Нина", [("sever", "USER")], is_active=False),
    _user("left", "Ушедший", "Глеб", []),
]


def _grant(key: str, module: str, name: str, **flags: Any) -> dict[str, Any]:
    return {
        "id": str(uid(f"grant:{key}")),
        "permission": {
            "id": str(uid(f"permission:{module}")), "name": name, "alias": module.lower(),
            "module": module, "defaults": {}, "created_at": CREATED, "updated_at": UPDATED,
        },
        "read": True, "create": False, "update": False, "delete": False, "actions": None,
        "scope": "COMPANY",
    } | flags  # fmt: skip


def permissions(user_id: str, company_id: str) -> list[dict[str, Any]]:
    """Права пользователя в компании (``user/{id}/permissions/``): только у участников."""
    member = any(
        u["id"] == user_id and any(m["company_id"] == company_id for m in u["company_users"])
        for u in USERS
    )
    if not member:
        return []
    key = f"{user_id}:{company_id}"
    return [
        _grant(f"{key}:disk", "DISK", "Диск", create=True),
        _grant(f"{key}:task", "TASK", "Задачи", actions={"approve": True, "export": False}),
    ]


def _calendar(key: str, year: int, organization: str | None = None) -> dict[str, Any]:
    return {
        "id": str(uid(f"calendar:{key}")), "api_client_id": None, "company_id": None,
        "organization_id": str(uid(f"org:{organization}")) if organization else None,
        "author_id": None, "created_at": CREATED, "updated_at": UPDATED,
        "name": f"Производственный календарь РФ {year}", "country_code": "RU",
        "region_code": "", "year": year, "version": 1, "effective_from": None,
        "is_active": True,
    }  # fmt: skip


CALENDARS: Final = [
    _calendar("ru-2026", 2026),
    _calendar("ru-2027", 2027),
    # Календарь организации: консоль берёт только общий календарь страны и его пропускает.
    _calendar("monolit-2026", 2026, organization="monolit"),
]


def _days(start: str, count: int = 1) -> list[date]:
    first = date.fromisoformat(start)
    return [first + timedelta(days=i) for i in range(count)]


SHORT: Final = 420
_OFF_2026 = [
    *_days("2026-01-01", 8), *_days("2026-02-23"), *_days("2026-03-09"),
    *_days("2026-05-01"), *_days("2026-05-11"), *_days("2026-06-12"),
    *_days("2026-11-04"), *_days("2026-12-31"),
]  # fmt: skip
_SHORT_2026 = [*_days("2026-04-30"), *_days("2026-06-11"), *_days("2026-11-03")]
# 2027 — выдуман: те же праздники без переносов.
_OFF_2027 = [
    *_days("2027-01-01", 8), *_days("2027-02-23"), *_days("2027-03-08"),
    *_days("2027-05-03"), *_days("2027-05-10"), *_days("2027-06-14"), *_days("2027-11-04"),
]  # fmt: skip


def _exception(calendar: str, day: date, minutes: int, reason: str) -> dict[str, Any]:
    return {
        "id": str(uid(f"exception:{calendar}:{day}")), "api_client_id": None,
        "company_id": None, "organization_id": None, "author_id": None,
        "created_at": CREATED, "updated_at": UPDATED,
        "calendar_id": str(uid(f"calendar:{calendar}")), "on_date": day.isoformat(),
        "minutes": minutes, "reason": reason,
    }  # fmt: skip


EXCEPTIONS: Final = [
    *(_exception("ru-2026", d, 0, "Праздник") for d in _OFF_2026),
    *(_exception("ru-2026", d, SHORT, "Предпраздничный день") for d in _SHORT_2026),
    *(_exception("ru-2027", d, 0, "Праздник") for d in _OFF_2027),
    # У календаря организации свои исключения: на стенде они не должны попасть в копию.
    _exception("monolit-2026", date(2026, 12, 21), 0, "Корпоратив"),
]


# --- HELP: выдуманные статьи справочного центра (#255) ------------------------------------
# Только придуманные тексты: настоящие статьи ASU в публичный репозиторий не попадают (ADR-0017).


def _guide(
    key: str,
    title: str,
    category: tuple[str, int] | None,
    tags: list[str],
    content: str,
    *,
    status: str = "ACTIVE",
    related: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "id": str(uid(f"guide:{key}")), "title": title, "content": content, "status": status,
        "category": None if category is None else {
            "id": str(uid(f"guide-category:{category[0]}")), "name": category[0],
            "order": category[1], "translations": [],
        },
        "tags": [{"id": str(uid(f"guide-tag:{t}")), "name": t} for t in tags],
        "related_guides": [{"id": str(uid(f"guide:{r}")), "title": r} for r in related],
        "translations": [], "attachments": [], "ui_regex": None, "created_at": CREATED,
    }  # fmt: skip


GUIDES: Final = [
    _guide("invite", "Как пригласить сотрудника в компанию", ("Компания и сотрудники", 1),
           ["приглашение", "сотрудники"],
           "# Приглашение\n\n1. Откройте «Сотрудники»\n2. Нажмите «Пригласить»\n"
           "3. Укажите почту и роль", related=("roles",)),
    _guide("roles", "Роли и права сотрудников", ("Компания и сотрудники", 1), ["права"],
           "Роль задаёт, какие разделы видит сотрудник.\n\n- **Администратор** — всё\n"
           "- **Участник** — свои задачи", related=("invite",)),
    _guide("upload", "Не загружается файл на диск", ("Диск", 2), ["диск", "загрузка"],
           "Проверьте размер файла: до 2 ГБ.\n\nЕсли ошибка повторяется, напишите в поддержку "
           "и приложите время попытки."),
    _guide("plain", "Статья без категории", None, [], "Короткая статья без категории и тегов."),
    _guide("draft", "Черновик: новый раздел отчётов", ("Отчёты", 3), ["отчёты"],
           "Ещё не опубликовано.", status="DRAFT"),
]  # fmt: skip
