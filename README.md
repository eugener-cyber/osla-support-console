# SupDesk

SupDesk — консоль поддержки OSLA Workspace, сервис для платформы ASU (рабочее имя ASU-S-SUPPORT).

- Разработка по двухагентной схеме: план каждого пакета работ утверждается до кода, каждый PR проверяет независимый Проверяющий, merge делает Проверяющий.
- До [передачи в DEV](docs/adr/0022-self-service-deploy.md#до-и-после-передачи) на stage выкладывает владелец своим конвейером на git.osla.ru, DEV готовит для него окружение один раз. На прод изменения идут через DEV: [docs/deploy-gitlab.md](docs/deploy-gitlab.md) ([ADR-0022](docs/adr/0022-self-service-deploy.md)).
- Внутренний тестовый стенд на заглушках ASU: [docs/stand.md](docs/stand.md) (`make stand-up`).
- Развернуть SupDesk на сервере OSLA по шагам и что ещё доделать: [docs/rollout.md](docs/rollout.md).
- Образ и развёртывание: [docs/deploy.md](docs/deploy.md) (`make image-check`).
- Правила работы: [CONTRIBUTING.md](CONTRIBUTING.md). Решения: [ADR-0001](docs/adr/0001-repo-and-service-structure.md), [ADR-0002](docs/adr/0002-staff-roles-and-yandex-login.md), [ADR-0003](docs/adr/0003-access-audit-log.md), [ADR-0007](docs/adr/0007-core-data-copy.md), [ADR-0008](docs/adr/0008-event-intake.md), [ADR-0009](docs/adr/0009-business-hours-and-calendar.md), [ADR-0010](docs/adr/0010-user-notifications.md), [ADR-0011](docs/adr/0011-product-event-store.md), [ADR-0012](docs/adr/0012-funnel-stage-dates.md), [ADR-0013](docs/adr/0013-pilot-dashboard-metrics.md), [ADR-0014](docs/adr/0014-service-image.md), [ADR-0015](docs/adr/0015-applications-and-account-managers.md), [ADR-0016](docs/adr/0016-staff-feedback.md), [ADR-0005](docs/adr/0005-frontend-location.md), [ADR-0006](docs/adr/0006-asu-sdk-dependency.md), [ADR-0022](docs/adr/0022-self-service-deploy.md), [ADR-0023](docs/adr/0023-bulk-ticket-actions.md), [ADR-0024](docs/adr/0024-ticket-merge.md), [ADR-0025](docs/adr/0025-ticket-routing.md), [ADR-0026](docs/adr/0026-reply-macros.md).

## Зависимости сервиса

- Python 3.14.0, Poetry 2 ([ADR-0006](docs/adr/0006-asu-sdk-dependency.md)).
- asu-s-sdk 0.3.19 из реестра пакетов ASU; вместе с ним Django 6.0, DRF, SimpleJWT, drf-spectacular, django-filter, Celery.
- Инструменты разработки: pytest, pytest-cov, pytest-mock, pytest-django, Black, isort, mypy, django-stubs, djangorestframework-stubs, pre-commit.

## Локальная проверка

```
uv python install 3.14.0
poetry env use "$(uv python find 3.14.0)"
poetry config http-basic.gitlab-pypi <имя_токена> <токен>   # токен на чтение реестра ASU
make install
make services   # Postgres 17 и Redis 7 в Docker на localhost
make check
```

## Интерфейс

Приложение в `frontend/`: React, Vite, TypeScript, Redux Toolkit, React Router, SCSS Modules, Vitest; структура — FSD, как во FRONT-CORE (ADR-0005). Node 22.

```
cd frontend
npm ci
npm run dev     # разработка
npm run check   # типы, линтер, форматирование, тесты, сборка
```

Пакеты FRONT-CORE (`@repo/*`, `@turbo/eslint-config`) лежат в приватном реестре: пока используются открытые аналоги.

Статус: WP1 (каркас сервиса) — SDK и Django-проект подключены (#10). Запуск: `make migrate`, `make run`; переменные — `cfg/example.env`.
