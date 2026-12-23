# Правила разработки SubTrack

## Источники и порядок работы

- Полностью прочитать `docs/spec.md`, `docs/backlog.md`, `docs/adr.md` и существующий код перед изменениями. ТЗ определяет обязательный MVP.
- Работать только над явно порученной задачей. Проверить DONE-зависимости, указать ID, цель, план и статус IN_PROGRESS. Следующую задачу начинать по отдельному поручению владельца.
- Предпочитать ветку `feature/ST-XX` или `fix/ST-XX` и небольшие коммиты `feat(ST-XX): ...`. Сохранять пользовательские изменения, не публиковать код и не пушить без разрешения.
- Согласовывать изменения scope, архитектуры, технологического стека, схемы хранения реальных данных и deployment с владельцем. Решения фиксировать ADR.
- После изменений выполнить релевантные и полные доступные проверки, обновить backlog и README. Переход REVIEW → DONE допустим при выполнении DoD из ТЗ. Если проверка заблокирована, указать BLOCKED с командой, кодом и причиной; удалённый CI без запуска явно PENDING.

## Архитектура и стиль

- Python 3.14, Django 5.2 LTS, PostgreSQL 17 и psycopg 3. uv и uv.lock обязательны; проверять совместимость и лицензии новых согласованных зависимостей.
- Модульный монолит. Тонкие views/forms, типизированные domain/services, ORM в models/selectors. Реализация слоёв по необходимости. Переиспользовать доменную логику из views и worker.
- Django Templates, HTMX и локальные CSS/JS при необходимости, Chart.js для графиков. Основной сценарий доступен без JS. RU/EN, доступные формы, responsive.
- Один worker запускает run_jobs каждые 60 секунд; PostgreSQL lock и outbox для надёжности (ST-09). Redis, Celery, SPA и микросервисы требуют согласования архитектуры.
- UUID для публичных ID, UTC timestamps, локальные даты как date, IANA timezone. Decimal для денег, numeric(18,4), minor units, HALF_UP для итогового отображения. Соблюдать инварианты §§3–6 ТЗ.
- Ruff, строгий mypy, ясные имена, типизированные интерфейсы, тесты happy/negative/edge. Миграции обязательны для изменения схемы.

## Безопасность

- Проверять owner на сервере для всех пользовательских операций, вложенных ID, export/import, worker; транзакции и ограничения БД обеспечивают согласованность. Чужой ресурс возвращает 404.
- Django sessions, пароль через штатное хеширование, CSRF, POST для изменений, cookie Secure в production, HTTPS и проверка proxy/host. Не отключать защиту для прохождения тестов.
- Секреты только в env/secret store. Не коммитить .env, учётные данные, токены или реальные выписки. Не отправлять банковские данные внешним сервисам. Логи только метаданные.
- Ограничения CSV, явный preview/confirm, идемпотентность, формульная инъекция при экспорте и TTL согласно ТЗ. В тестах синтетические данные.
- Все интеграционные тесты на PostgreSQL. SQLite не является заменой. Проверять миграции на чистой БД.

## Команды

- `uv sync --locked`
- `uv run --locked ruff check .`
- `uv run --locked ruff format --check .`
- `uv run --locked mypy`
- `uv run --locked --env-file .env python manage.py check`
- `uv run --locked --env-file .env python manage.py makemigrations --check --dry-run`
- `uv run --locked --env-file .env pytest --cov --cov-report=term-missing`
- `docker compose up --build --wait`, `docker compose exec -T web python manage.py migrate --check`

Эквиваленты через Makefile и PowerShell приведены в README. Отчёт задачи содержит изменённые файлы, миграции, команды и exit codes, ограничения, статус CI и следующий ID.
