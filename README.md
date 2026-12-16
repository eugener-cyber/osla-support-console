# OSLA Support Console

Консоль поддержки OSLA Workspace — сервис для платформы ASU (рабочее имя ASU-S-SUPPORT).

- Разработка по двухагентной схеме: план каждого пакета работ утверждается до кода, каждый PR проверяет независимый Проверяющий, merge делает Проверяющий.
- Развёртывание на ASU выполняют разработчики ASU.
- Правила работы: [CONTRIBUTING.md](CONTRIBUTING.md). Решения: [ADR-0001](docs/adr/0001-repo-and-service-structure.md), [ADR-0005](docs/adr/0005-frontend-location.md).

## Зависимости сервиса

- Python 3.14, Poetry 2.
- Инструменты разработки: pytest, pytest-cov, pytest-mock, Black, isort, mypy, pre-commit.
- Сервисы и пакеты ASU (asu-s-sdk, Django, DRF, Celery, Constance) подключаются в задаче #10.

## Локальная проверка

```
make install
make check
```

Статус: подготовка, WP1 (каркас сервиса) ждёт токена на чтение пакета `asu-s-sdk`.
