POETRY ?= poetry

.PHONY: install lint typecheck test docs check

install:
	$(POETRY) install --no-root

lint:
	$(POETRY) run black --check src scripts
	$(POETRY) run isort --check-only src scripts

typecheck:
	$(POETRY) run mypy

test:
	$(POETRY) run pytest --cov --cov-report=term-missing

docs:
	$(POETRY) run python scripts/check_docs.py

check: lint typecheck test docs
