.PHONY: sync lint types check migrations test checks up down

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

up:
	docker compose up --build --wait

down:
	docker compose down
