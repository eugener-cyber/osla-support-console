"""Настройки Django-проекта консоли поддержки.

Только связующий код по шаблону сервисов ASU. Все значения берутся из окружения
(пример — `cfg/example.env`); секретов по умолчанию нет. Решения — ADR-0006.
"""

from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from support.services.business_time import WorkSchedule

SRC_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = SRC_DIR.parent

# Окружения, где допустимы короткий ключ, DEBUG и HTTP без редиректа.
DEV_ENVIRONMENTS = frozenset({"local", "test"})
# Правило ASU (envs ASU-S-CHAT): вне legacy dev общий ключ не короче 32 символов, в dev — непустой.
SHORT_KEY_ENVIRONMENTS = DEV_ENVIRONMENTS | {"dev"}
MIN_SECRET_KEY_LENGTH = 32


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Не задана переменная окружения {name}")
    return value


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, "true" if default else "false").strip().lower()
    if value not in {"true", "false"}:
        raise ImproperlyConfigured(f"{name}: ожидается true или false")
    return value == "true"


ENVIRONMENT = _require("ENVIRONMENT").lower()
IS_DEV = ENVIRONMENT in DEV_ENVIRONMENTS

# Общий ключ ASU: им же подписаны JWT пользователей (ADR-0006).
SECRET_KEY = _require("DJANGO_SECRET_KEY")
if ENVIRONMENT not in SHORT_KEY_ENVIRONMENTS and len(SECRET_KEY) < MIN_SECRET_KEY_LENGTH:
    raise ImproperlyConfigured(
        f"DJANGO_SECRET_KEY короче {MIN_SECRET_KEY_LENGTH} символов вне local/test/dev"
    )

DEBUG = _flag("DEBUG")
if DEBUG and not IS_DEV:
    raise ImproperlyConfigured("DEBUG допустим только в local/test")


def _hosts(name: str) -> list[str]:
    value = _require(name)
    # В CORE эта переменная — JSON-список; молча принять его здесь значило бы отклонять все запросы.
    if value.startswith("[") or '"' in value:
        raise ImproperlyConfigured(f"{name}: ожидается список через запятую, а не JSON")
    return [host.strip() for host in value.split(",") if host.strip()]


ALLOWED_HOSTS = _hosts("ALLOWED_HOSTS")

ASU_MODULE_NAME = "SUPPORT"
with (REPO_DIR / "pyproject.toml").open("rb") as pyproject:
    VERSION: str = tomllib.load(pyproject)["tool"]["poetry"]["version"]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.postgres",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
    "asu_s_sdk.django.health",
    "asu_s_sdk.django.webhooks",
    "support",
]

MIDDLEWARE = [
    # Первым: preflight идёт без токена и не должен дойти до проверки доступа.
    "support.middleware.ClientCorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    # Staff API — на сессии с кукой: CSRF обязателен (ADR-0002).
    "django.middleware.csrf.CsrfViewMiddleware",
    # Автор действий в журнале — сотрудник из сессии (ADR-0003).
    "support.middleware.StaffActorMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "project.urls"
WSGI_APPLICATION = "project.wsgi.application"
ASGI_APPLICATION = "project.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "CONN_HEALTH_CHECKS": True,
        "NAME": _require("POSTGRES_NAME"),
        "USER": _require("POSTGRES_USER"),
        "PASSWORD": _require("POSTGRES_PASSWORD"),
        "HOST": _require("POSTGRES_HOST"),
        "PORT": _require("POSTGRES_PORT"),
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_HOST = _require("REDIS_HOST")

# Внутренний API Core (WP4): адрес и пользователь для обязательного заголовка X-User-Id.
ASU_S_CORE_HOST = _require("ASU_S_CORE_HOST")
CORE_SERVICE_USER_ID = _require("CORE_SERVICE_USER_ID")
# Внутренний API CATALOG (WP8): производственный календарь для нормативов.
ASU_S_CATALOG_HOST = _require("ASU_S_CATALOG_HOST")
# Внутренний API NOTIFICATIONS (WP8e): уведомления и письма пользователям.
ASU_S_NOTIFICATIONS_HOST = _require("ASU_S_NOTIFICATIONS_HOST")

# Источник базы знаний (#255, ADR-0017): package — zip-пакеты, help — справочный центр ASU.
KB_SOURCE = os.environ.get("KB_SOURCE", "package").strip()
if KB_SOURCE not in {"package", "help"}:
    raise ImproperlyConfigured("KB_SOURCE: ожидается package или help")
# Внутренний API HELP. При package может быть пустым: тогда события HELP получают ошибку и
# обрабатываются командой webhook_retry, когда адрес задан.
ASU_S_HELP_HOST = (
    _require("ASU_S_HELP_HOST")
    if KB_SOURCE == "help"
    else os.environ.get("ASU_S_HELP_HOST", "").strip()
)

# Вход сотрудников через Яндекс ID и сверка с Яндекс 360 (ADR-0002). Хосты меняются только
# на стенде, где их подменяет заглушка.
YANDEX_CLIENT_ID = _require("YANDEX_CLIENT_ID")
YANDEX_CLIENT_SECRET = _require("YANDEX_CLIENT_SECRET")
YANDEX_REDIRECT_URI = _require("YANDEX_REDIRECT_URI")
YANDEX_360_ORG_ID = _require("YANDEX_360_ORG_ID")
YANDEX_360_TOKEN = _require("YANDEX_360_TOKEN")
# Хосты по http допустимы только на стенде и в тестах (ревью #76): боевой вход нельзя
# случайно направить на заглушку.
PLAIN_HTTP_YANDEX_ENVIRONMENTS = DEV_ENVIRONMENTS | {"stand"}


def _yandex_host(name: str, default: str) -> str:
    value = os.environ.get(name, default).strip().rstrip("/")
    if ENVIRONMENT not in PLAIN_HTTP_YANDEX_ENVIRONMENTS and not value.startswith("https://"):
        raise ImproperlyConfigured(f"{name}: вне стенда и тестов — только https://")
    return value


YANDEX_OAUTH_HOST = _yandex_host("YANDEX_OAUTH_HOST", "https://oauth.yandex.ru")
YANDEX_LOGIN_HOST = _yandex_host("YANDEX_LOGIN_HOST", "https://login.yandex.ru")
YANDEX_360_HOST = _yandex_host("YANDEX_360_HOST", "https://cloud-api.yandex.net")
# Переключатель Архитектора 17.12.2026: вход вне рабочих часов (по умолчанию разрешён).
STAFF_LOGIN_OUTSIDE_HOURS = _flag("STAFF_LOGIN_OUTSIDE_HOURS", default=True)

# Лимит входа сотрудников (#148, #151): решение Архитектора 20.12.2026 — 20 запросов в минуту с
# адреса. Мягче — только на стенде и в тестах: сквозные тесты входят много раз с одного адреса.
LOOSE_LOGIN_RATE_ENVIRONMENTS = DEV_ENVIRONMENTS | {"stand"}
STAFF_LOGIN_RATE_DEFAULT = "20/min"
_RATE_PERIODS = {"sec": 1, "min": 60, "hour": 3600, "day": 86400}


def _per_second(rate: str) -> float:
    count, period = rate.split("/")
    return int(count) / _RATE_PERIODS[period]


def _login_rate(name: str) -> str:
    value = os.environ.get(name, "").strip() or STAFF_LOGIN_RATE_DEFAULT
    count, _, period = value.partition("/")
    if not count.isdecimal() or int(count) < 1 or period not in _RATE_PERIODS:
        raise ImproperlyConfigured(f"{name}: ожидается <число>/<sec|min|hour|day>, например 20/min")
    if ENVIRONMENT not in LOOSE_LOGIN_RATE_ENVIRONMENTS and _per_second(value) > _per_second(
        STAFF_LOGIN_RATE_DEFAULT
    ):
        raise ImproperlyConfigured(f"{name}: вне стенда и тестов — не больше 20 запросов в минуту")
    return value


STAFF_LOGIN_RATE = _login_rate("STAFF_LOGIN_RATE")

# Срок хранения событий продукта, дней (ADR-0011; решение Архитектора 17.12.2026 — 90).
_retention = os.environ.get("PRODUCT_EVENT_RETENTION_DAYS", "90").strip()
if not _retention.isdigit() or int(_retention) < 1:
    raise ImproperlyConfigured("PRODUCT_EVENT_RETENTION_DAYS: целое число дней, не меньше 1")
PRODUCT_EVENT_RETENTION_DAYS = int(_retention)


def _positive(name: str, default: int) -> int:
    value = os.environ.get(name, str(default)).strip()
    if not value.isdigit() or int(value) < 1:
        raise ImproperlyConfigured(f"{name}: целое число, не меньше 1")
    return int(value)


# Правила этапов воронки (ADR-0012; решение Архитектора 17.12.2026).
FUNNEL_TEAM_USERS = _positive("FUNNEL_TEAM_USERS", 3)
FUNNEL_ACTIVE_USERS = _positive("FUNNEL_ACTIVE_USERS", 3)
FUNNEL_ACTIVE_WINDOW_DAYS = _positive("FUNNEL_ACTIVE_WINDOW_DAYS", 7)
FUNNEL_REGULAR_WEEKS = _positive("FUNNEL_REGULAR_WEEKS", 3)

# Очередь обращений (#68): решённые и закрытые за последние N дней видны без фильтра статуса.
QUEUE_FINAL_DAYS = _positive("QUEUE_FINAL_DAYS", 30)

# Заявки (ADR-0015, #111): сроки хранения закрытых, дней (решение Архитектора 18.12.2026),
# письмо ответственному АМ и адрес консоли для ссылки в письме (пусто — письмо без ссылки).
APPLICATION_SPAM_RETENTION_DAYS = _positive("APPLICATION_SPAM_RETENTION_DAYS", 30)
APPLICATION_REJECTED_RETENTION_DAYS = _positive("APPLICATION_REJECTED_RETENTION_DAYS", 365)
# Контакт сделки с отказом стирается через столько дней после закрытия (#193, ADR-0018).
DEAL_LOST_RETENTION_DAYS = _positive("DEAL_LOST_RETENTION_DAYS", 365)


# Число доверенных прокси перед подом API (#148): 0 — адрес клиента из REMOTE_ADDR; больше 0 —
# только если ingress дописывает адрес в X-Forwarded-For (docs/deploy.md).
NUM_PROXIES = int(os.environ.get("NUM_PROXIES", "0"))


# Вход сотрудников только из сети OSLA (#73, ADR-0002): CIDR через запятую, пусто — не проверять.
def _networks(name: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    found = []
    for raw in (part.strip() for part in os.environ.get(name, "").split(",")):
        if not raw:
            continue
        try:
            found.append(ipaddress.ip_network(raw, strict=True))
        except ValueError:
            raise ImproperlyConfigured(f"{name}: неверная сеть {raw!r}") from None
    if found and NUM_PROXIES < 1:
        # Перед API всегда стоит nginx образа интерфейса (#164): при 0 адрес клиента — адрес пода.
        raise ImproperlyConfigured(
            f"{name} требует NUM_PROXIES ≥ 1: перед API стоит nginx образа интерфейса"
        )
    return tuple(found)


STAFF_NETWORKS = _networks("STAFF_NETWORKS")


def _origins(name: str) -> tuple[str, ...]:
    """Адреса ровно в том виде, в каком их шлёт браузер в ``Origin``: сравнение точное."""
    found = tuple(o.strip() for o in os.environ.get(name, "").split(",") if o.strip())
    for origin in found:
        match = re.fullmatch(r"(https?)://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[1-9]\d{0,4})?", origin)
        if (
            match is None
            or (match[1] == "http" and not IS_DEV)
            or match[3] == {"http": ":80", "https": ":443"}[match[1]]
        ):
            raise ImproperlyConfigured(
                f"{name}: неверный адрес {origin!r}, ожидается https://хост[:порт] без пути"
            )
    return found


# Адреса приложения OSLA, из которых браузер вызывает клиентский API (#305). Пусто — CORS выключен.
CORS_ALLOWED_ORIGINS = _origins("CORS_ALLOWED_ORIGINS")


# Якорь журнала доступа (#55, ADR-0003): адреса аудиторов ИБ через запятую. Из настроек, а не из
# таблицы сотрудников: владелец БД не должен уметь подменить получателя. Пусто — только логи.
def _emails(name: str) -> tuple[str, ...]:
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    found = tuple(a.strip() for a in os.environ.get(name, "").split(",") if a.strip())
    for address in found:
        try:
            validate_email(address)
        except ValidationError:
            raise ImproperlyConfigured(f"{name}: неверный адрес") from None
    return found


AUDIT_ANCHOR_EMAILS = _emails("AUDIT_ANCHOR_EMAILS")

# Отклонённые вебхуки хранятся столько дней, обработанные очищаются сразу (#81, ADR-0008).
WEBHOOK_ERROR_RETENTION_DAYS = _positive("WEBHOOK_ERROR_RETENTION_DAYS", 7)
APPLICATION_EMAIL_ENABLED = _flag("APPLICATION_EMAIL_ENABLED", default=True)
# Письмо инженеру L3 об открытой на него эскалации (#210).
ESCALATION_EMAIL_ENABLED = _flag("ESCALATION_EMAIL_ENABLED", default=True)
# Самый дальний срок эскалации от текущего момента, дней (#210).
ESCALATION_MAX_DAYS = 30
# Напоминания о задачах по сделкам (#193): шлются, только пока включён модуль «Продажи (CRM)».
DEAL_REMINDER_EMAIL_ENABLED = _flag("DEAL_REMINDER_EMAIL_ENABLED", default=True)
# Замечания сотрудников о консоли (#172, ADR-0016): по умолчанию выключены.
FEEDBACK_ENABLED = _flag("FEEDBACK_ENABLED")


MAX_SITE_TOKENS = 2


def _site_tokens(name: str) -> tuple[str, ...]:
    """Сервисные токены сервера сайта (ADR-0015): до двух, чтобы менять токен без простоя.

    Пусто — приём заявок с сайта выключен. Слабый или повторённый токен останавливает запуск.
    """
    raw = os.environ.get(name, "").strip()
    tokens = tuple(token.strip() for token in raw.split(",")) if raw else ()
    if len(tokens) > MAX_SITE_TOKENS:
        raise ImproperlyConfigured(f"{name}: не больше {MAX_SITE_TOKENS} токенов")
    if len(set(tokens)) != len(tokens):
        raise ImproperlyConfigured(f"{name}: токены не должны повторяться")
    for token in tokens:
        if len(token) < MIN_SECRET_KEY_LENGTH or any(char.isspace() for char in token):
            raise ImproperlyConfigured(
                f"{name}: токен — не короче {MIN_SECRET_KEY_LENGTH} символов, без пробелов"
            )
    return tokens


SITE_INTAKE_TOKENS = _site_tokens("SITE_INTAKE_TOKENS")
CONSOLE_PUBLIC_URL = os.environ.get("CONSOLE_PUBLIC_URL", "").strip().rstrip("/")

# Сессия консоли: кука только для HTTP, по HTTPS, без отправки с чужих сайтов (ADR-0002).
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_NAME = "osla_console_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_SAMESITE = "Lax"
# Куку CSRF читает фронтенд и шлёт значение в X-CSRFToken.
CSRF_COOKIE_HTTPONLY = False


def _schedule() -> WorkSchedule:
    """Рабочие часы службы. До экрана настроек (#21) — из окружения (ADR-0009)."""
    try:
        return WorkSchedule(
            timezone=ZoneInfo(_require("SUPPORT_TZ")),
            day_start=time.fromisoformat(_require("SUPPORT_DAY_START")),
            day_end=time.fromisoformat(_require("SUPPORT_DAY_END")),
        )
    except ZoneInfoNotFoundError:
        raise ImproperlyConfigured("SUPPORT_TZ: неизвестный часовой пояс") from None
    except ValueError as exc:
        raise ImproperlyConfigured(f"Рабочие часы службы: {exc}") from None


SUPPORT_SCHEDULE = _schedule()
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_HOST,
        "KEY_PREFIX": ASU_MODULE_NAME,
    }
}

LANGUAGE_CODE = "ru"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.NamespaceVersioning",
    # Staff API — только сессия консоли; JWT ASU здесь даёт 401. Клиентские эндпоинты и
    # вебхуки задают свою аутентификацию явно (ADR-0002).
    "DEFAULT_AUTHENTICATION_CLASSES": ("support.api.authentication.StaffSessionAuthentication",),
    # Запрет по умолчанию: только действующий сотрудник консоли (ADR-0002). Эндпоинты для
    # сервисов ASU открывают себе доступ явно.
    "DEFAULT_PERMISSION_CLASSES": ("support.api.permissions.IsActiveStaff",),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "EXCEPTION_HANDLER": "asu_s_sdk.utils.rest_framework.exception_handler.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "asu_s_sdk.asu_rest.views.schema.AsuAutoSchema",
    "UNAUTHENTICATED_USER": None,
    # Адрес клиента для лимитов (#148): число доверенных прокси перед подом. 0 — REMOTE_ADDR;
    # больше 0 — только если ingress дописывает адрес в X-Forwarded-For (docs/deploy.md).
    "NUM_PROXIES": NUM_PROXIES,
    # Пороги лимитов (#148, решения Архитектора 20.12.2026). Из окружения — только порог входа.
    "DEFAULT_THROTTLE_RATES": {
        "staff_login": STAFF_LOGIN_RATE,
        "client_tickets": "20/hour",
        "contact_messages": "30/hour",
        "feedback": "10/10m",
        "deal_company_match": "30/hour",
    },
}

# Подпись JWT — общий ключ ASU, алгоритм по умолчанию SimpleJWT (HS256).
SIMPLE_JWT = {"SIGNING_KEY": SECRET_KEY}

SPECTACULAR_SETTINGS = {
    "TITLE": "SupDesk API",
    # Одинаковые имена полей с разными наборами значений — свои имена перечислений (#105).
    "ENUM_NAME_OVERRIDES": {
        "TicketQueueEnum": ["owner", "technical", "commercial"],
        "TicketBulkActionEnum": "support.api.tickets.BULK_ACTIONS",
        "AuditActionEnum": "support.models.AuditAction",
        "ApplicationStatusEnum": "support.api.applications.ALL_STATUSES",
        "ApplicationCloseStatusEnum": "support.api.applications.CLOSE_STATUSES",
        "ApplicationChannelEnum": "support.api.applications.MANUAL_SOURCES",
        "TicketStatusEnum": ["new", "in_progress", "waiting_user", "resolved", "closed"],
        "ProblemStatusEnum": ["open", "in_development", "fixed", "closed"],
        "IncidentStatusEnum": [
            "investigating",
            "identified",
            "monitoring",
            "resolved",
            "cancelled",
        ],
        "IncidentEditableStatusEnum": ["investigating", "identified", "monitoring"],
        "StaffTicketStatusEnum": [
            "new",
            "in_progress",
            "waiting_user",
            "waiting_staff",
            "resolved",
            "closed",
        ],
        "FeedbackStatusEnum": ["new", "work", "testing", "done", "reject"],
        "TicketEventKindEnum": ["status", "type", "section"],
        "FeedbackKindEnum": ["bug", "net", "mesh", "idea", "feat"],
    },
    "VERSION": VERSION,
    "SERVE_INCLUDE_SCHEMA": False,
    # Схему читают только сотрудники консоли (ADR-0006, решение Архитектора 20.12.2026, #148).
    "SERVE_PERMISSIONS": ["support.api.permissions.IsActiveStaff"],
    "SERVE_AUTHENTICATION": ["support.api.authentication.StaffSessionAuthentication"],
    "SCHEMA_PATH_PREFIX": r"/api/v1",
}
SCALAR_REFERENCE = {"url": "/api/v1/schema/"}

CELERY_BROKER_URL = REDIS_HOST
CELERY_RESULT_BACKEND = REDIS_HOST
CELERY_TIMEZONE = "UTC"
CELERY_ACCEPT_CONTENT = ["application/json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_BROKER_TRANSPORT_OPTIONS = {"global_keyprefix": ASU_MODULE_NAME}
CELERY_BEAT_SCHEDULE = {
    # Очистка вебхуков старше 3 месяцев, как требует README SDK. 03:00 UTC — 06:00 МСК.
    "clear_asu_webhook_task": {
        "task": "asu_s_sdk.django.webhooks.tasks.clear_asu_webhook_task",
        "schedule": crontab(hour=3, minute=0),
    },
    # Очистка тел обработанных вебхуков и удаление отклонённых (#81): раз в 10 минут.
    "trim_webhook_events_task": {
        "task": "support.tasks.trim_webhook_events_task",
        "schedule": crontab(minute="*/10"),
    },
    # Якорь журнала доступа вне БД (#55). 03:30 UTC — 06:30 МСК, после ночных очисток.
    "audit_anchor_task": {
        "task": "support.tasks.audit_anchor_task",
        "schedule": crontab(hour=3, minute=30),
    },
    # Копия производственного календаря (ADR-0009). 01:00 UTC — 04:00 МСК.
    "sync_calendar_task": {
        "task": "support.tasks.sync_calendar_task",
        "schedule": crontab(hour=1, minute=0),
    },
    # Блокировки сотрудников из Яндекс 360 (ADR-0002): раз в 5 минут.
    "sync_yandex360_task": {
        "task": "support.tasks.sync_yandex360_task",
        "schedule": crontab(minute="*/5"),
    },
    # События продукта старше срока хранения (ADR-0011). 02:30 UTC — 05:30 МСК.
    "delete_expired_events_task": {
        "task": "support.tasks.delete_expired_events_task",
        "schedule": crontab(hour=2, minute=30),
    },
    # Даты этапов воронки по новым событиям (ADR-0012): раз в 10 минут.
    "update_company_stages_task": {
        "task": "support.tasks.update_company_stages_task",
        "schedule": crontab(minute="*/10"),
    },
    # Закрытые заявки старше срока хранения (ADR-0015). 02:45 UTC — 05:45 МСК.
    "delete_expired_applications_task": {
        "task": "support.tasks.delete_expired_applications_task",
        "schedule": crontab(hour=2, minute=45),
    },
    # Контакты сделок с отказом старше срока (ADR-0018). 02:50 UTC — 05:50 МСК.
    "anonymize_expired_deals_task": {
        "task": "support.tasks.anonymize_expired_deals_task",
        "schedule": crontab(hour=2, minute=50),
    },
    # Напоминания о задачах по сделкам (#193). 05:00 UTC — 08:00 МСК, к началу дня.
    "remind_deal_tasks_task": {
        "task": "support.tasks.remind_deal_tasks_task",
        "schedule": crontab(hour=5, minute=0),
    },
    # Просроченные сессии консоли. 02:00 UTC — 05:00 МСК.
    "clear_sessions_task": {
        "task": "support.tasks.clear_sessions_task",
        "schedule": crontab(hour=2, minute=0),
    },
}

# Безопасность. Сервис стоит за ingress ASU, который завершает TLS (ADR-0006).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# HTTPS обеспечивает ingress; сервисы ASU и пробы Kubernetes ходят внутри кластера по HTTP,
# поэтому редиректа нет (security.W008 заглушено, ADR-0006).
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0 if IS_DEV else 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = not IS_DEV
SECURE_CONTENT_TYPE_NOSNIFF = True
CSRF_COOKIE_SECURE = not IS_DEV
X_FRAME_OPTIONS = "DENY"
# HSTS preload — решение владельца домена, не сервиса (ADR-0006).
SILENCED_SYSTEM_CHECKS = ["security.W008", "security.W021"]
