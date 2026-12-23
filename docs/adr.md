# ADR-001 — архитектура SubTrack MVP

Статус: принято, требования раздела 2 [ТЗ](spec.md).

## Решение

- Python 3.14, Django 5.2 LTS (>=5.2.8), PostgreSQL 17 и psycopg 3.
- Модульный монолит, Django ORM, forms, auth и server-side templates. HTMX, локальные CSS/JS и Chart.js применяются при реализации соответствующих экранов.
- uv с lockfile, Ruff, mypy и django-stubs, pytest, pytest-django, coverage, Playwright для E2E.
- Один отдельный worker вызывает run_jobs каждые 60 секунд. Блокировки PostgreSQL, журнал, outbox и повторные попытки вводятся в ST-09.
- SMTP через Mailpit в dev, Gunicorn/WSGI и Caddy с HTTPS в production. Отдельные настройки, тома и секреты dev/prod. Production deployment относится к ST-15.
- Денежная арифметика Decimal, локальный календарь и UTC timestamps, явные пользовательские курсы и подтверждение CSV-импорта.

## Обоснование

Встроенные Django auth, формы, CSRF, админка и ORM уменьшают объём кода. PostgreSQL обеспечивает ограничения и транзакционные блокировки для согласованности состояния. Один сервис приложения и worker позволяют эксплуатировать MVP с минимальной инфраструктурой. Progressive enhancement сохраняет доступность основных операций.

## ST-01

Зафиксировать Python 3.14.11 и Django 5.2.20 с актуальными исправлениями на дату начала. [Python 3.14.11](https://www.python.org/downloads/release/python-31411/), [Django 5.2.20](https://www.djangoproject.com/weblog/2026/dec/02/security-releases/).

Dev использует Django runserver, PostgreSQL, SMTP Mailpit, worker с проверкой БД. Встроенный Django пользователь заменён до первой миграции на UUID User с email и регистронезависимым ограничением Lower(email). Production-настройки требуют явных секретов. HSTS и trusted proxy включаются после проверки реальной конфигурации.

Изменения архитектуры требуют отдельного ADR и согласования владельца.
