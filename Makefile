.PHONY: sync lint types check migrations test checks up down security performance coverage

sync:
	uv sync --locked

lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .

types:
	uv run --locked --group browser mypy

check:
	uv run --locked --env-file .env python manage.py check

migrations:
	uv run --locked --env-file .env python manage.py makemigrations --check --dry-run

test:
	uv run --locked --env-file .env pytest --cov --cov-report=term-missing

checks: sync lint types check migrations test

security:
	uv run --locked python scripts/security.py

performance:
	uv run --locked --group browser --env-file .env pytest tests/performance.py -s -q

coverage:
	uv run --locked --group browser --env-file .env pytest tests/unit --cov --cov-report=json:unit.json
	uv run --locked --group browser python scripts/check_coverage.py unit.json unit
	uv run --locked --group browser --env-file .env pytest --cov --cov-report=term-missing --cov-report=json:full.json
	uv run --locked --group browser python scripts/check_coverage.py full.json

up:
	docker compose up --build --wait

down:
	docker compose down
