POETRY ?= poetry
# Переменные из cfg/test.env для тестов и локального запуска (заглушки, не секреты).
WITH_TEST_ENV = set -a && . cfg/test.env && set +a &&

.PHONY: install lint typecheck test docs check services run migrate worker image-check frontend-image-check stand-env stand-up stand-down stand-logs e2e gitlab-push

install:
	$(POETRY) install --no-root

lint:
	$(POETRY) run black --check src scripts stand
	$(POETRY) run isort --check-only src scripts stand

typecheck:
	$(WITH_TEST_ENV) $(POETRY) run mypy

test:
	$(WITH_TEST_ENV) $(POETRY) run pytest --cov --cov-report=term-missing

docs:
	$(POETRY) run python scripts/check_docs.py

check: lint typecheck test docs

# Postgres и Redis для тестов и локального запуска, только на localhost.
services:
	docker run -d --rm --name osla-support-pg -p 127.0.0.1:5432:5432 \
		-e POSTGRES_USER=support -e POSTGRES_PASSWORD=support-local-only -e POSTGRES_DB=support postgres:17
	docker run -d --rm --name osla-support-redis -p 127.0.0.1:6379:6379 redis:7

run:
	$(WITH_TEST_ENV) $(POETRY) run python src/manage.py runserver

migrate:
	$(WITH_TEST_ENV) $(POETRY) run python src/manage.py migrate

worker:
	$(WITH_TEST_ENV) $(POETRY) run celery --workdir src -A project worker -l info

# Сборка и проверка образа Dockerfile.ci (docs/deploy.md); нужны `make services` и pypi.env.
image-check:
	scripts/image_check.sh

# Образ интерфейса (#163): статика, защитные заголовки, прокси в API и закрытые маршруты.
frontend-image-check:
	scripts/frontend_image_check.sh

# Внутренний тестовый стенд на заглушках ASU (docs/stand.md).
stand-env:
	POETRY=$(POETRY) stand/run.sh env

stand-up:
	POETRY=$(POETRY) stand/run.sh up

stand-down:
	POETRY=$(POETRY) stand/run.sh down

stand-logs:
	stand/run.sh logs

# Сквозные тесты (#141): сброс стенда к данным заглушки, затем Playwright. Стенд остаётся работать.
e2e:
	POETRY=$(POETRY) stand/run.sh reset
	cd frontend && E2E_PYTHON="$$($(POETRY) env info -p)/bin/python" npx playwright test -c e2e

# Выкладка (docs/deploy-gitlab.md): develop из GitHub в репозиторий выкладки на git.osla.ru.
# SSH-ключ — у владельца или deploy key с правом записи; в репозитории ключа нет.
# Отправляем только develop: в main на git.osla.ru изменения переносит DEV (docs/deploy-gitlab.md, «Ветки и прод»).
GITLAB_REMOTE ?= git@git.osla.ru:evgeniy.redin/osla_console.git
gitlab-push:
	git push $(GITLAB_REMOTE) develop:develop
