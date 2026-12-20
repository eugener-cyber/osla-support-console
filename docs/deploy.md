# Развёртывание серверной части

Образ собирается из `Dockerfile.ci` и содержит API, worker и beat. Решения и вопросы к ASU описаны в [ADR-0014](adr/0014-service-image.md). Порядок выкатки (решение Архитектора от 17.12.2026): сначала тестовый стенд без боевых данных, затем готовый билд передаётся разработчикам ASU.

Интерфейс консоли (`frontend/`) в этот образ не входит (ADR-0005).

## Сборка

SDK ставится из пакетного реестра ASU. Нужен deploy token проекта SDK с единственным правом `read_package_registry` (ADR-0006). Учётные данные кладутся в файл `pypi.env` в корне контекста сборки, права 600:

```
POETRY_HTTP_BASIC_GITLAB_PYPI_USERNAME=<имя deploy token>
POETRY_HTTP_BASIC_GITLAB_PYPI_PASSWORD=<deploy token>
```

Файл не коммитится (он есть в `.gitignore`), после сборки его нужно удалить. Его копирует только этап builder, в итоговом образе файла нет. Kaniko запускается с `--cache=false`, чтобы слой builder не попал в кэш реестра:

```
/kaniko/executor --context . --dockerfile Dockerfile.ci --cache=false --destination <реестр>/osla-support-console:<tag>
```

При локальной сборке слой с `pypi.env` остаётся в кэше Docker. `make image-check` сам удаляет промежуточный образ этапа builder (метка `osla-support-console.stage=builder`). Если собирали иначе, удалите его командой `docker image prune -f --filter label=osla-support-console.stage=builder`, а при сборке через BuildKit — `docker builder prune`.

Локально и в CI образ собирает и проверяет `make image-check` (`scripts/image_check.sh`). Для этого нужны Postgres и Redis из `make services`. Скрипт проверяет:

- процесс работает от UID 10001;
- в образе нет `pypi.env`;
- значений из него нет в `docker history` и `docker inspect`;
- версия сервиса совпадает с `pyproject.toml`;
- миграции применяются;
- `/health/` и `/ready/` отвечают 200;
- worker и beat стартуют.

## Процессы

| Процесс | Команда | Реплики |
|---|---|---|
| Миграции (init job до остальных) | `python manage.py migrate --noinput` | одна, при каждом релизе |
| API | команда образа: gunicorn на `GUNICORN_BIND` (по умолчанию `0.0.0.0:8000`) | по нагрузке |
| Worker | `celery -A project worker -l info` | одна и больше |
| Beat | `celery -A project beat -l info -s /tmp/celerybeat-schedule` | **строго одна** |

Рабочий каталог образа — `/app/src`. Миграции в startup процессов не дублируются.

Gunicorn настраивается переменными окружения:

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `GUNICORN_WORKERS` | 2 | число процессов |
| `GUNICORN_TIMEOUT` | 30 | таймаут запроса, с |
| `GUNICORN_BIND` | `0.0.0.0:8000` | адрес и порт |

Логи доступа и ошибок пишутся в stdout и stderr.

## Окружение

Полный список переменных — `cfg/example.env`. Без обязательной переменной сервис не стартует. Секреты передаются только из Secret Kubernetes, в образе их нет.

TLS завершает ingress ASU. Схему запроса Django берёт из заголовка `X-Forwarded-Proto` (`SECURE_PROXY_SSL_HEADER`, ADR-0006). Поэтому ingress должен выставлять этот заголовок, иначе не будут работать кука сессии с флагом `Secure` и вход через Яндекс ID.


## Первый администратор

Сотрудников консоли заводит администратор в самой консоли. Первого администратора на новом стенде заводит одноразовая команда (ADR-0002):

```
python manage.py create_admin --login <адрес в домене организации> --name "<ФИО>"
```

Команда работает, только если в консоли нет ни одного действующего администратора. Она же восстанавливает доступ, если Яндекс 360 заблокировал последнего администратора. Вход привяжется к аккаунту Яндекса при первом входе.

## Проверка после выкладки

При первой выкладке за ingress войдите в консоль через Яндекс ID. Так проверяется, что `X-Forwarded-Proto` доходит до Django и кука сессии с флагом `Secure` работает. Образ этого проверить не может.

```
curl --fail https://<хост>/health/
curl --fail https://<хост>/ready/
```

Схема API (`/api/v1/schema/`) и документация (`/api/docs/`) открываются только сотруднику консоли с сессией (ADR-0006).
