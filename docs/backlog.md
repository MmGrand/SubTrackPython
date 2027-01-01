# Backlog SubTrack v1.0

Источник требований: [spec.md](spec.md), разделы 9–12.

Статусы: TODO → IN_PROGRESS → REVIEW → DONE. BLOCKED — проверка или зависимость заблокирована, PILOT_PENDING — ожидается пилот ST-16.

| ID | Задача | Зависимости | Приоритет | Статус |
|---|---|---|---|---|
| ST-01 | Каркас проекта и CI | — | P0 | DONE |
| ST-02 | Аккаунты, настройки и базовый интерфейс | ST-01 | P0 | DONE |
| ST-02-UI | Единый дизайн текущих страниц и элементов управления | ST-02 | P0 | DONE |
| ST-03 | Модели подписок и справочники | ST-02 | P0 | DONE |
| ST-04 | CRUD и жизненный цикл | ST-03 | P0 | DONE |
| ST-05 | Расписание и учёт платежей | ST-03, ST-04 | P0 | DONE |
| ST-06 | Календарь и платежный интерфейс | ST-05 | P0 | DONE |
| ST-07 | Мультивалютность | ST-05 | P0 | DONE |
| ST-08 | Dashboard, аналитика и прогноз | ST-05, ST-06, ST-07 | P0 | DONE |
| ST-09 | Уведомления/worker | ST-05, ST-02 | P0 | DONE |
| ST-10 | CSV preview/import | ST-02, ST-03 | P0 | DONE |
| ST-11 | Выявление регулярности | ST-10, ST-04, ST-05 | P0 | DONE |
| ST-12 | Экспорт, приватность и управление данными | ST-07, ST-09, ST-10, ST-11 | P0 | DONE |
| ST-13 | UI polish и локализация | ST-02–ST-12 | P1 | DONE |
| ST-14 | Security, тесты и устойчивость | ST-01–ST-13 | P1 | DONE |
| ST-15 | Production deployment и release v1.0 | ST-14 | P1 | TODO |
| ST-16 | Пользовательская приёмка и пилот | ST-15 | P1 | TODO |

## Объём задач и критерии приёмки

### ST-01 — Каркас проекта и CI (P0; зависит: нет)
Сгенерировать репо, структуру Django, custom User до первой миграции, settings, uv.lock, Docker dev (web/db/worker/mailpit; worker пока health/no-op явно), .env.example, Makefile, README, AGENTS.md, ADR, lint/types/test pipeline, health endpoints, минимальный layout. Никаких реальных секретов. Проверки: свежий clone -> env -> docker compose up --build -> migrations -> /health/ready 200; uv sync --locked; smoke pytest; CI run. Артефакты: локальный запуск, команда тестов, main protected workflow instructions.

### ST-02 — Аккаунты, настройки и базовый интерфейс (P0; ST-01)
Signup/email verification/login/logout/reset, Profile RU/EN/TZ/currency, rate limits, навигация и страницы ошибок, first-run/empty state. Mailpit; test-only email backend. Проверки: незавершённое подтверждение не даёт доступа к кабинету; link expiry/reuse, password reset, session isolation, CSRF, logout, mobile.

### ST-03 — Модели подписок и справочники (P0; ST-02)
Models Category/CatalogService/Subscription/ScheduleRevision/Occurrence, constraints, fixtures с 10 нейтральными сервисами (не цены), migrations, selectors, Django admin только staff. Доменные enum, Decimal validators. Проверки: недопустимые циклы/суммы, уникальность, cross-owner, миграции чистой DB и повторный seed.

### ST-04 — CRUD и жизненный цикл (P0; ST-03)
Создать/редактировать собственную подписку в личном кабинете, поиск/фильтры/пагинация, категории, pause/resume/cancel/archive; ревизии для изменений и история цен; integration tests HTTP/permissions. Проверки: create->edit->pause->resume->cancel->archive; старые ревизии сохранены, чужие UUID отклоняются, invalid form не меняет БД. До ST-05 кнопки связанных платежей не показывать.

### ST-05 — Расписание и учёт платежей (P0; ST-03,04)
ST-03 и ST-04 DONE. Цель — формировать расписание и вести историю платежей без дублей. План — календарные функции, синхронизация при изменениях и в run_jobs, операции с фактами, проверка T03/T04 на PostgreSQL и полный набор проверок.

Чистые функции календарной арифметики, materialize idempotent (worker + при изменении), paid/skip/correct/overdue/void, ручной прошлый факт, history. Блокировки, уникальность. Проверки: даты/Leap/DST/месяц 31-го/год/неделя; будущий тариф, пауза, отмена, оплаченный не перезаписывается; повтор и параллельный run, пропуск запуска, сумма Decimal. Два пользователя в timezone UTC+/-; неизменяемые факты.

### ST-06 — Календарь и платежный интерфейс (P0; ST-05)
ST-05 DONE. Цель — просматривать планы в календаре, подтверждать оплату или пропуск и находить факты в истории. План — выборки и формы поверх ST-05, страницы RU/EN, проверки PostgreSQL и браузера, полный набор проверок и отчёт.

Календарь месяца и список, смена месяцев, фильтры, read-only данные, подтверждения оплаты/пропуска, history и empty/error. Проверки E2E: подписка с 31 января -> февраль -> март, paid -> история, mobile/desktop, неполные данные не ломают страницу.

### ST-07 — Мультивалютность (P0; ST-05)
ST-05 DONE. Цель — оценивать суммы платежей в базовой валюте с явным указанием недостающих курсов. План — ручные курсы в настройках, пересчёт Decimal в платежах и календаре, T05, проверки PostgreSQL и браузера, полный прогон и отчёт.

FXRate model/form, Decimal conversion service, редактируемый rate + дата, валидные currencies, отображение оригинала и known/unknown group; смена base. Проверки: JPY precision, отсутствующий курс, отрицательный курс, same currency=1, base change, rounding; aggregates round after sum. Не добавлять API FX до v1.0.

### ST-08 — Dashboard, аналитика и прогноз (P0; ST-05,06,07)
ST-05, ST-06 и ST-07 DONE. Цель — видеть факт, прогноз и среднюю месячную стоимость. План — выборки и расчёты, обзор и аналитика RU/EN, T06, браузер и полный прогон на PostgreSQL, отчёт.

Implement агрегаты, графики и доступные таблицы, upcoming/trial/overdue, факт/план/модель, нормализованная стоимость, фильтр периода/категории. Проверки на fixture 2 подписки 10 USD ежемесячно и 120 USD ежегодно, точный прогноз по датам, отмена, paid не дублирует план, FX missing label, performance select_related. Нет неподтверждённых экономий.

### ST-09 — Уведомления/worker (P0; ST-05,02)
ST-05 и ST-02 DONE. Цель — напоминать об оплате и завершении пробного периода в приложении и по почте. План — настройки и миграции, планирование в run_jobs, очередь SMTP и диагностика, интерфейс RU/EN, T07 и полный прогон.

Notification/preferences/outbox, DB lock, scheduler, job run heartbeat, in-app + SMTP, Mailpit, TTL cleanup hook, retry/lease. Проверки: local 09:00, offsets, trial vs payment, disabled, due already paid, repeated run no duplicate in-app, SMTP fail/retry, crash recovery, concurrency, restart/catch-up. Документировать at-least-once email.

### ST-10 — CSV preview/import (P0; ST-02,03)
ST-02 и ST-03 DONE. Цель — проверить и подтвердить операции из собственной выписки. План — ограниченная загрузка и сопоставление, предпросмотр, дедупликация, подтверждение и удаление, очистка через worker, T08/T10, браузер и полный прогон.

Importer, mapping/wizard, robust format/limits, valid/invalid preview, explicit partial confirmation, batch fingerprint and dedup, idempotency, privacy TTL + delete, synthetic fixtures. Проверки: UTF8/BOM/CP1251, delimiters, ambiguous date/decimal/direction, 20k + oversized, invalid rows, repeated and overlapping imports, same row duplicates, two owner isolation, no raw file persistence.

### ST-11 — Выявление регулярности (P0; ST-10,04,05)
ST-10, ST-04 и ST-05 DONE. Цель — проверить регулярные списания по операциям и принять решение о подписке. План — алгоритм §5, миграция и пересчёт, действия владельца, интерфейс RU/EN, T09, браузер, полный прогон и отчёт.

Pure Python algorithm as §5; score/evidence, candidates view, manual edit/accept/reject/link, detection explainability, conflict/dedup/transaction. Проверки: fixture weekly/monthly/annual/false positives/variable/credit/currency; ambiguous merchant not auto merged; duplicate accept, rejection with no new evidence; no fact created. Demo workflow import -> candidate -> subscription -> calendar.

### ST-12 — Экспорт, приватность и управление данными (P0; ST-07,09,10,11)
ST-07, ST-09, ST-10 и ST-11 DONE. Цель — дать владельцу доступ к копии своих данных и управлению удалением. План — JSON v1 и два CSV, повторная проверка пароля, удаление аккаунта и сессий, ссылка на историю партий, карта данных, T10/T11 и полный прогон.

JSON versioned schema (metadata + all user-owned entities, no password hashes/session tokens); CSV subscriptions/payments UTF-8 BOM; formula injection protection; settings export/delete with reauth via password + clear irreversible warning; delete imported data separately; cascade, invalidate sessions; privacy data map, retention/backup instructions, operator fields placeholders must be filled before public launch. Тест: export only own data, CSV malicious prefix safe, account delete data/sessions/outbox, batch delete leaves subscription.

### ST-13 — UI polish и локализация (P1; ST-02–12)
ST-02–ST-12 и ST-02-UI DONE. Цель — удобные пользовательские экраны на двух языках и трёх ширинах. План — аудит экранов, правки общих компонентов и переводов, T12 и T15 на PostgreSQL с Playwright и axe, визуальная проверка и полный прогон.

Проверка всех экранов, responsive 360/768/1440, RU/EN перевод всех видимых строк, accessibility keyboard/labels/focus/loading/empty/errors, контраст, no dead buttons, design tokens, local assets, screenshot docs. Проверки: ручной сценарий с выключенным JS для основных форм, Playwright mobile/desktop, axe basic checks, visual checklist. Не менять доменные расчёты ради дизайна.

### ST-14 — Security, тесты и устойчивость (P1; ST-01–13)
ST-01–ST-13 и ST-02-UI DONE. Цель — проверить безопасность и устойчивость по §10. План — аудит доступа, негативные и конкурентные тесты, пороги покрытия и сканеры в CI, замеры чтений и импорта, полный прогон и отчёт.

Тестовая матрица §10; permission audit всех endpoints, CSRF, throttling, upload/export cases, DB migration checks, race conditions, audit deps/secret scan, lint/type fixes, query/latency/large import measurements; зафиксировать результаты. Gate: no known critical/high security findings; не снижать проверки для зелёного CI, не выключать HTTPS/CSRF. Unit coverage >=85% для доменных календарных, денежных и detection модулей; общий coverage >=75% (измерить; исключать только явно объяснённые generated/static). E2E обязательны независимо от покрытия.

### ST-15 — Production deployment и release v1.0 (P1; ST-14)
Prod Docker image, reverse proxy, env examples, migrations release command, static files, private DB, SMTP setup, backup/restore scripts with safe defaults, runbook, release checklist, README с архитектурой, скриншотами, demo anonymized seed, walkthrough, test commands, limitations; changelog, tag v1.0.0 only after gates. Тест локального production-like compose и fresh DB; smoke (TLS staging если доступно; локально проверка settings, не имитировать публичный TLS). Restore backup to isolated DB and verify counts/readability; CI green; no TODO for required scope. Если нет VPS/domain/SMTP credentials, пометить PUBLIC_DEPLOY_BLOCKED и передать команду/шаги владельцу, не утверждать что приложение доступно в интернете.

### ST-16 — Пользовательская приёмка и пилот (P1; ST-15)
Владелец проходит сценарий: зарегистрироваться -> 3 подписки в 2 валютах -> курс -> календарь -> факт -> уведомление -> CSV -> кандидаты -> экспорт/удаление тестового аккаунта. 3–5 добровольных пользователей на staging (без реальных выписок на публичном демо), по возможности проверить возврат через 7 дней. Исправить блокирующие баги; не требовать реальных пользователей для технической готовности code release, но явно отметить PILOT_PENDING, если недоступны. Критерии: нет блокирующих проблем, ошибки понятны, основной сценарий <5 минут (измерить вручную), список известных ограничений. Реальный релиз требует production readiness + согласование владельца.

## Definition of Done

Код и документация согласованы, миграции воспроизводимы, новые тесты покрывают happy/negative/edge, локальные проверки выполнены и результаты зафиксированы, CI пройден или честно указан PENDING. При блокере статус BLOCKED с конкретной причиной. Release gates и T01–T15 закреплены в разделе 10 ТЗ.

## Отчёт ST-01

23.12.2026 — ST-01 DONE. Python 3.14.11, uv 0.14.0, Django 5.2.20, PostgreSQL 17.12 и psycopg 3.3.11 проверены. Локальная ветка feature/ST-01; код проверен на коммитах 0a5ae95 и dac744b, включая чистый локальный clone с отдельным томом БД.

| Проверка | Результат |
|---|---|
| `uv sync --locked` | 0, lockfile воспроизводим |
| `uv run --locked ruff check .` | 0 |
| `uv run --locked ruff format --check .` | 0 |
| `uv run --locked mypy` | 0, 24 файла |
| `uv run --locked --env-file .env python manage.py check` | 0 |
| `uv run --locked --env-file .env python manage.py makemigrations --check --dry-run` | 0, изменений нет |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing` | 0, 13 тестов, 78% покрытия |
| `docker compose up --build --wait` | 0, 4 сервиса, миграции применены на чистой БД |
| `docker compose exec -T web python manage.py migrate --check` | 0 |
| `docker compose exec -T worker python manage.py run_jobs` | 0, проверка БД |
| HTTP /, /health/live, /health/ready, Mailpit | 200 на каждый запрос |
| Docker web UID | 999 (не root) |
| Чистый локальный clone → новый .env → docker compose up --build --wait | 0, чистая PostgreSQL и все миграции |
| Linux-контейнер чистой копии: uv sync --locked, Ruff check/format, mypy, Django check, makemigrations --check --dry-run, migrate --check | Все 0 |
| Linux-контейнер: pytest --cov --cov-report=term-missing | 0, 13 тестов, 78%, test settings и PostgreSQL |
| Остановка/восстановление тестовой БД | 0, readiness 503 при остановке, liveness 200; readiness 200 после запуска |
| GitHub Actions | PASS, checks 38 с, compose-smoke 55 с; [запуск PR №1](https://github.com/MmGrand/SubTrackPython/actions/runs/51355518332), коммит a9e894d |

Миграция: `apps/accounts/migrations/0001_initial.py` (кастомный User с UUID и регистронезависимой уникальностью email). Worker выполняет проверку БД в no-op режиме; реализация задач и outbox относится к ST-09. Настройки production требуют отдельного окружения, deployment — ST-15. Инструкция по защите main приведена в README. Все последующие задачи TODO. Следующая по зависимостям ST-02, только по отдельному поручению.

## Отчёт ST-02

23.12.2026 — ST-02 DONE. Зависимость ST-01 DONE, ветка `feature/ST-02` от `main` (`88111c9`). Python 3.14.11, uv 0.14.0, Django 5.2.20, PostgreSQL 17.12, psycopg 3.3.11 и tzdata 2026.6. Новые зависимости не добавлены, `uv.lock` воспроизводим.

Реализованы регистрация, подтверждение email по одноразовой ссылке и повторная отправка, вход и POST-выход, восстановление пароля, блокировка доступа неподтверждённых аккаунтов, персональные настройки RU/EN, IANA timezone и десяти валют, ограничения частоты запросов в PostgreSQL. Добавлены лендинг, навигация, кабинет с пустым состоянием, формы и страницы ошибок. Проверены CSRF, конкурентная регистрация и подтверждение ссылки, изоляция сессий и настроек, истечение и повторное использование ссылок, ошибки SMTP, миграция существующего пользователя, доступность health без загрузки сессии.

Миграция `apps/accounts/migrations/0002_ratelimitbucket_profile.py` добавляет Profile (OneToOne к User, включая существующие аккаунты) и RateLimitBucket с индексом срока действия. Миграции применены в Compose и в чистой тестовой PostgreSQL на обеих платформах. Отдельный интеграционный тест переводит схему с `0001_initial` на `0002_ratelimitbucket_profile` с существующей записью пользователя и проверяет профиль.

Изменённые группы файлов:

- `apps/accounts/` — модели, backend, формы, сервисы, middleware, маршруты, views, миграция.
- `apps/core/`, `config/` — кабинет, ошибки, HTTP-защита, редактирование секретных ссылок в логах, настройки auth и URL.
- `templates/`, `static/css/base.css`, `locale/{ru,en}/LC_MESSAGES/django.{po,mo}` — UI, адаптивность и переводы.
- `tests/integration/test_accounts.py`, `tests/integration/test_user.py` — интеграционные проверки и обновление ожидаемого поведения auth.
- `README.md`, `docs/adr.md`, `docs/backlog.md` — сценарии запуска, решения и отчёт.

| Проверка | Результат |
|---|---|
| `uv sync --locked` | 0, lockfile воспроизводим |
| `uv run --locked ruff check .` | 0 |
| `uv run --locked ruff format --check .` | 0, 43 файла |
| `uv run --locked mypy` | 0, 33 исходных файла |
| `uv run --locked --env-file .env python manage.py check` | 0 |
| `uv run --locked --env-file .env python manage.py makemigrations --check --dry-run` | 0, изменений нет |
| `uv run --locked --env-file .env python manage.py compilemessages --ignore .venv --ignore .tools` | 0, RU и EN |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing` | 0, 36 тестов, 90% покрытия (Windows; 18,28 с) |
| `docker compose up --build --wait` | 0, четыре healthy-сервиса, миграция применена |
| `docker compose exec -T web python manage.py migrate --check` | 0 |
| `docker compose exec -T worker python manage.py run_jobs` | 0, проверка БД |
| `docker compose exec -T web pytest --cov --cov-report=term-missing` | 0, 36 тестов, 90% покрытия (Linux; 11,03 с) |
| HTTP /, /health/live, /health/ready, Mailpit | 200 на каждый запрос |
| `node .tools/st02-browser-smoke.mjs` (локальный Chrome CDP smoke) | 0, реальные формы при отключённом JavaScript, 360×800 и 1440×900, без горизонтального скролла, подписи полей, RU/EN, оба SMTP-письма в Mailpit, вход, выход, смена профиля и сброс пароля |
| HTTP-логи Compose | 0, шесть запросов к секретным ссылкам замаскированы, необработанных ссылок 0 |
| GitHub Actions | PENDING, удалённый CI для ST-02 не запускался |

Браузерный smoke выявил несовместимость Referrer-Policy `no-referrer` с проверкой Origin обычных HTML-форм. Политика изменена на `same-origin`, повторный сценарий с CSRF успешно завершён. Публичная регистрация использует атомарную вставку без ошибки конфликта уникальности при повторном или конкурентном запросе, чтобы избежать записи конфликтующих данных аккаунта в журнал PostgreSQL. Использован установленный Chrome, временный профиль и синтетические адреса в локальной почте. Созданные для браузерной проверки аккаунты и профили удалены. Скрипт проверки сохранён в локальном игнорируемом каталоге `.tools`, ручной повтор проверки описан в README. Общий Playwright E2E и полный аудит UI предусмотрены дальнейшими задачами. Определение клиентского IP при фактической конфигурации доверенного reverse proxy относится к ST-15.

Следующая по зависимостям ST-03, статус TODO. Для начала требуется отдельное поручение владельца.

## Отчёт ST-02-UI

24.12.2026 — DONE. Зависимость ST-02 DONE. Отдельное поручение владельца по дизайну всех реализованных страниц и оформлению новых элементов интерфейса. Запрос на создание локальной ветки отклонён, изменения подготовлены в рабочем дереве `feature/ST-02`.

Обновлены общая навигация, главная, пустое состояние кабинета, профиль и формы аккаунта. Страницы ошибок получают общее оформление через базовый шаблон. В гостевом примере доступны фильтрация по категории, поиск и раскрытие строк. Личный кабинет показывает настройки пользователя и пустое состояние. Подключены локальные иконки и общие правила сброса стилей, включая списки ошибок, подсказки и элементы выбора. При включённом JS доступны стилизованные списки с клавиатурным управлением и поиск по часовым поясам. При отключённом JS Django принимает обычные select, вид нативной панели в браузерах без поддержки `base-select` определяет ОС.

Файлы: `templates/base.html`, `templates/home.html`, `templates/dashboard.html`, формы в `templates/accounts/` и `templates/registration/`, `templates/ui/`, `static/css/base.css`, `static/img/`, `static/js/ui.js`, `apps/core/views.py`, каталоги RU/EN, `tests/integration/test_ui.py`, AGENTS.md, README и backlog. Изменений схемы БД и новых зависимостей нет.

| Проверка | Exit code и результат |
|---|---|
| `uv sync --locked` | 0 |
| `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy` | 0 каждая |
| `uv run --locked --env-file .env python manage.py check`, `makemigrations --check --dry-run`, `compilemessages -i .venv -i .tools` | 0 каждая |
| `uv run --locked --env-file .env pytest tests/integration/test_ui.py -q --tb=short` | 0, 4 теста после подключения тестовой БД для проверки ошибок регистрации |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing` | 0, Windows, PostgreSQL, 40 тестов, покрытие 91% |
| `docker compose up --build --wait` | 0, четыре healthy-сервиса |
| `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0 каждая |
| `docker compose exec -T web pytest --cov --cov-report=term-missing` | 0, Linux, PostgreSQL, 40 тестов, покрытие 91% |
| `node --check static/js/ui.js`, `git diff --check` | 0 каждая |
| `node .tools/ui-smoke.mjs` (локальная проверка Chrome через CDP) | 0, RU/EN, 360/768/1200/1280/1440 px, проверены поиск, фильтр, раскрытие строк, выбор с клавиатуры, возврат фокуса, страницы с отключённым JS. Кабинет и настройки проверялись на HTML, отрендеренном Django для синтетического профиля. |

Удалённый CI — PENDING. Следующий ID по зависимостям ST-03, статус TODO.

## Отчёт ST-03

24.12.2026 — DONE. Зависимость ST-02 DONE, ветка `feature/ST-03`. Цель — хранение подписок, ревизий условий и событий оплаты с изоляцией данных владельца. Пройдены этапы IN_PROGRESS → REVIEW → DONE.

- В `apps/subscriptions/` добавлены модели Category, CatalogService, Subscription, ScheduleRevision и BillingOccurrence по §3 ТЗ, перечисления циклов и статусов, Decimal-валидация, выборки с проверкой владельца и вложенных UUID, staff admin и фикстура `catalog_services.json`. Повторная загрузка сохраняет UUID десяти сервисов и восстанавливает исходное содержимое записей.
- Миграция `0001_initial` создаёт пять таблиц и ограничения PostgreSQL, включая составной внешний ключ для категории и владельца. `0002_interval_and_amount_guards` исключает NaN и задаёт поле интервала с проверкой до преобразования в int. Проверены установка на чистой тестовой PostgreSQL и последовательное применение в локальной Compose.
- Приложение подключено в `config/settings/base.py`. Обновлены README RU/EN, ADR, backlog и переводы `locale/{ru,en}/LC_MESSAGES/django.{po,mo}`. Тесты в `tests/integration/test_subscriptions.py` покрывают границы интервалов, точность JPY и остальных валют, статусы и реквизиты оплаты, уникальность, cross-owner, архив, каскад при удалении владельца, повторную загрузку и права админки.

| Проверка | Exit code и результат |
|---|---|
| `uv sync --locked` | 0 |
| `uv run --locked ruff check .`, `ruff format --check .`, `mypy` | 0 каждая, 52 файла Ruff, 39 файлов mypy |
| `uv run --locked --env-file .env python manage.py check`, `makemigrations --check --dry-run`, `compilemessages -i .venv -i .tools` | 0 каждая, схема согласована, RU/EN скомпилированы |
| `uv run --locked --env-file .env pytest tests/integration/test_subscriptions.py -q --tb=short -x` | 0, 31 тест на PostgreSQL |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing -q --tb=short` | 0, Windows, 71 тест, покрытие 94%, модули subscriptions 100% |
| `docker compose up --build --wait` | 0, четыре healthy-сервиса, обе миграции применены |
| `docker compose exec -T web python manage.py migrate --check`, `showmigrations subscriptions`, `docker compose exec -T worker python manage.py run_jobs` | 0 каждая, обе миграции отмечены [X], worker подключился к БД |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, PostgreSQL, 71 тест, покрытие 94% |
| `node --check static/js/ui.js`, `git diff --check`, `git diff --cached --check` | 0 каждая |

Удалённый CI — PENDING. Следующий ID ST-04, статус TODO, требуется отдельное поручение владельца.

## Отчёт ST-04

25.12.2026 — DONE. Зависимость ST-03 DONE, ветка `feature/ST-04`. Этапы IN_PROGRESS → REVIEW → DONE. Цель — управление собственными подписками и категориями с историей условий.

- Подписки и категории доступны из кабинета на русском и английском языках. Добавлены поиск, фильтры, сортировка, пагинация по 25 записей, карточка, редактирование и подтверждение переходов. Проверены пауза, отмена, возобновление и архив. Архив сохраняет историю, чужие UUID возвращают 404, изменение требует POST и CSRF.
- Миграция `apps/subscriptions/migrations/0003_replaced_revision.py` добавляет `ReplacedRevision` для всех прежних версий на ту же дату. При конкурентных правках транзакция блокирует подписку. Для цены, вступающей в силу позднее, список и карточка выбирают условия на локальную дату пользователя. Проверены запросы к PostgreSQL, граница часового пояса, сохранность оплаченных событий, атомарность ошибок, архивные категории и история цен.
- Изменения в `apps/subscriptions/` (модели, миграция, выборки, формы, сервисы, маршруты и представления), `apps/core/views.py`, `config/urls.py`, `templates/subscriptions/`, общей навигации, обзоре, профиле, компоненте сервиса, `static/css/base.css`, переводах RU/EN, `tests/integration/test_subscription_views.py`, README, ADR и backlog. Новых зависимостей нет.

| Проверка | Exit code и результат |
|---|---|
| `uv sync --locked` | 0 |
| `uv run --locked ruff check .`, `ruff format --check .`, `mypy` | 0 каждая, 58 файлов форматирования, 44 файла mypy |
| `uv run --locked --env-file .env python manage.py check`, `makemigrations --check --dry-run`, `migrate --check`, `showmigrations subscriptions`, `compilemessages -i .venv -i .tools` | 0 каждая, схема согласована, 0001–0003 применены, оба языка скомпилированы |
| `uv run --locked --env-file .env pytest tests/integration/test_subscription_views.py -q --tb=short` | 0, 26 тестов PostgreSQL |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing -q --tb=short` | 0, Windows, 97 тестов на отдельной чистой PostgreSQL, покрытие 94% |
| `docker compose up --build --wait` | 0, web, db, worker и mailpit healthy |
| `docker compose exec -T web python manage.py` с `check`, `migrate --noinput`, `migrate --check`, `showmigrations subscriptions` и `makemigrations --check --dry-run` | 0 каждая, 0003 применена |
| `docker compose exec -T worker python manage.py run_jobs` | 0, соединение с БД |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, 97 тестов PostgreSQL, покрытие 94% |
| `curl.exe -fsS` для /, /health/live, /health/ready и Mailpit | 0 каждая, HTTP 200 |
| `node --check static/js/ui.js`, `git diff --check`, `git diff --cached --check` | 0 каждая |
| Локальная проверка Chrome через CDP на временной тестовой БД | 0, RU/EN на 360/768/1440 px, страницы без горизонтальной прокрутки, раскрытие и поиск в списках, Tab, стрелки, Enter, Escape, создание с выключенным JS. Первый запуск в песочнице потерял соединение с Chrome. Повтор с доступом к браузеру прошёл. Вспомогательный сценарий находится в игнорируемом каталоге `.tools`. |

Исправление ST-04 по отзыву владельца. В `templates/accounts/profile.html` ссылка на категории перенесена в шапку настроек. Заголовок «Мой профиль» снова открывает карточку. В `tests/integration/test_ui.py` добавлена проверка расположения заголовка и ссылки. Проверка Chrome RU/EN для 360/768/1024/1440 px на временной PostgreSQL прошла с кодом 0. На широком экране заголовки выровнены, на всех ширинах блоки разделены отступами. Целевой pytest — 4 теста, полный — 97, покрытие 94%. Ruff check/format, mypy, Django check, проверка миграций и git diff --check завершились с кодом 0.

Удалённый CI — PENDING. Следующий ID ST-05, статус TODO, требуется отдельное поручение владельца. Генерация расписания и управление платежами относятся к ST-05.

ST-04 · DONE. Правки по четырём замечаниям владельца, ST-02-UI и ST-03 DONE. Этапы IN_PROGRESS → REVIEW → DONE. В `static/css/base.css` сохранён градиент на всех фазах наведения для основной кнопки, для поиска оставлена одна рамка с мягкой подсветкой, у строки подписки выделяются фон и стрелка. В `templates/ui/date_picker.html` и `static/js/date-picker.js` добавлен локальный календарь полей дат с ручным вводом, клавиатурой, локальной датой профиля и выбором даты без JS через браузер. Подключены формы подписки и возобновления, переводы RU/EN, регрессионные проверки в `tests/integration/test_subscription_views.py`. Обновлён README. Миграций и зависимостей нет.

Проверки повторены после правок. Ruff check, format --check (после форматирования теста), mypy, Django check, makemigrations --check --dry-run, migrate --check, compilemessages, node --check для ui.js и date-picker.js, git diff --check — код 0. Целевой pytest — 28 тестов, полный pytest на PostgreSQL в Windows и Linux Compose — по 99 тестов с покрытием 94%, код 0. Compose up --build --wait, migrate --check и run_jobs — код 0. Chrome CDP на временной тестовой БД, RU/EN, 360/768/1440 px — код 0. Проверены переходы при наведении, поиск на главной, в фильтрах и списке часовых поясов, подсветка строки, выбор 29 февраля, клавиатура и возврат фокуса по Escape, создание, правка, возобновление и резервные поля без JS. Удалённый CI — PENDING. ST-05 TODO.

ST-04 · DONE. Маска ручного ввода дат, ST-03 и ST-02-UI DONE. Этапы IN_PROGRESS → REVIEW → DONE. В `static/js/date-picker.js` цифры разделяются автоматически для RU и EN, поддерживаются вставка ISO, редактирование частей даты, удаление и цифровая клавиатура. В `apps/subscriptions/forms.py` даты требуют полный год. Обновлены `tests/integration/test_subscription_views.py` и README. Миграций нет.

Код 0 у всех итоговых проверок. Целевой pytest — 28 тестов. Полный `pytest --cov --cov-report=term-missing -q --tb=short` на PostgreSQL в Windows и Linux Compose — 99 тестов в каждой среде, покрытие 94%. Chrome CDP RU/EN на 360/768/1440 px — проверены посимвольный ввод, разделители, вставка, Backspace/Delete, правка в середине, очистка, выбор в календаре и сохранение 29 февраля. Проверены Ruff check и format --check, mypy, Django check, makemigrations --check --dry-run, migrate --check, node --check static/js/date-picker.js, git diff --check, docker compose up --build --wait и команда worker run_jobs. Удалённый CI — PENDING. ST-05 TODO.

## Отчёт ST-05

**DONE** · ST-03 и ST-04 DONE · IN_PROGRESS → REVIEW → DONE · ветка `feature/ST-05`.

В `apps/subscriptions/schedule.py` реализована календарная арифметика от исходной даты. В `apps/subscriptions/services.py` и `apps/core/management/commands/run_jobs.py` добавлены генерация по ревизиям, восстановление после простоя и синхронизация при изменении подписки. Горизонт включает локальное сегодня + 366 дней. Пауза, отмена и архив сохраняют прошлые планы и подтверждённые операции. Конкурентные вызовы используют транзакции и блокировку подписки PostgreSQL.

В `apps/subscriptions/payments.py` реализованы подтверждение, пропуск, явное исправление и ввод прошлого факта. В `apps/subscriptions/selectors.py` добавлена история по плановым и фактическим датам. По согласованию хранится текущий факт без журнала исправлений. До первой ревизии для ручного платежа используется начальный тариф. Схема, миграции и зависимости прежние. Обновлены README, ADR, каталоги RU/EN (`django.po` и `django.mo`), тесты `tests/unit/test_schedule.py`, `tests/integration/test_billing.py`, `test_subscription_views.py` и `test_worker.py`.

Проверки T03/T04 включают 31 января, 29 февраля, интервалы N, DST, UTC+/UTC−, горизонт, смену условий, пробный период, длительную паузу, простой 400 дней, права двух владельцев, сохранение оплаченных и пропущенных дат, Decimal/JPY и параллельный запуск двух worker с двумя подтверждениями. Интеграционные тесты используют отдельную тестовую базу PostgreSQL с применением миграций.

| Команда | Код выхода и результат |
|---|---|
| `uv sync --locked` | 0 |
| `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy` | 0 у каждой после форматирования и исправления типов в тестах |
| `uv run --locked --env-file .env python manage.py` с `check`, `makemigrations --check --dry-run`, `migrate --check`, `compilemessages` | 0 у каждой, изменений схемы нет |
| `uv run --locked --env-file .env pytest tests/unit/test_schedule.py tests/integration/test_billing.py tests/integration/test_worker.py tests/integration/test_subscription_views.py -q --tb=short -x` | 0, 71 тест |
| `uv run --locked --env-file .env pytest --cov --cov-report=term-missing -q --tb=short` | 0, 140 тестов, 95% |
| `docker compose up --wait db`, `docker compose up --build --wait` | 0 у каждой, PostgreSQL 17 и все четыре сервиса доступны |
| `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0 у каждой, обработана одна активная подписка |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, 140 тестов, 95% |
| `git diff --check` | 0 |
| `git diff --cached --check` | 2 при наличии пустых строк в конце двух шаблонов. После удаления лишних строк — 0 |

Удалённый CI — PENDING. Следующий ID ST-06, статус TODO. Платёжный интерфейс требует отдельного поручения владельца.

## Отчёт ST-06

ST-06 DONE · зависимость ST-05 DONE · IN_PROGRESS → REVIEW → DONE · ветка `feature/ST-06`.

В календаре по плановым датам доступны переходы между месяцами и выбор дня. Список и история поддерживают фильтры по периоду, подписке и статусу, включая просрочку. История фактических оплат учитывает обе границы периода в часовом поясе профиля. У каждого события видны статус, план и доступные фактические данные. Подтверждение оплаты и пропуска использует транзакционные сервисы ST-05 и возвращает к исходным фильтрам.

Файлы — `apps/subscriptions/{payment_forms,payment_views,selectors}.py`, `config/urls.py`, шаблоны `payments/` (index, month, event, confirm), навигация `templates/base.html`, шаблоны подписок (detail, list, price, terms), `static/css/base.css`, RU/EN `django.po` и `django.mo`, `tests/integration/test_payment_views.py`, README и backlog. Изменений схемы, миграций и зависимостей нет.

Тесты на PostgreSQL проверяют календарь, период оплаты и дату плана, границы часовых поясов, DST, точность EUR и JPY, архив, два аккаунта и вложенные UUID, CSRF, повторный POST, смену статуса между запросами, пустой результат и ошибки. Число запросов календаря совпадает для одной и шести подписок.

В таблице для Windows `uv` обозначает `.tools/uv.exe`, команды Django и pytest выполняются через `uv run --locked --env-file .env`.

| Команды | Код выхода и результат |
|---|---|
| `uv sync --locked` | 0 |
| `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy` | 0 у каждой |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --check`, `compilemessages -i .venv -i .tools` | 0 у каждой |
| `pytest tests/integration/test_payment_views.py -q --tb=short --disable-warnings --show-capture=no` | 0, 25 тестов |
| `pytest --cov --cov-report=term-missing -q --tb=short` | 0, Windows, 165 тестов, 95% |
| `node --check static/js/ui.js`, `node --check static/js/date-picker.js` | 0 у каждой |
| `pytest .tools/test_browser06.py -s -q --tb=short --show-capture=no` | 0, локальный Chrome CDP на временной PostgreSQL. RU/EN, 360/768/1440 px, 31.01 → 29.02 → 31.03, оплата → история, клавиатура и открытый список, без горизонтального скролла. С отключённым JS проверены оплата, пропуск и пустая выборка на 360 px. Вспомогательные файлы в игнорируемом каталоге .tools |
| `docker compose up --wait db`, `docker compose up --build --wait` | 0 у каждой, четыре healthy-сервиса |
| `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0 у каждой, обработаны две подписки |
| `curl.exe -fsS` для локальных `/health/live`, `/health/ready` | 0 у каждой, status ok |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 1 при одновременном запуске с Windows из-за занятой тестовой БД (DuplicateDatabase). После завершения Windows повтор с кодом 0, Linux, 165 тестов, 95% |
| `git diff --check` | 0 |

При промежуточных проверках исправлены ошибка шаблона суммы, форматирование, типы и лишний импорт. Локальные прогоны Windows и Compose используют одно имя временной БД, их следует запускать последовательно. Удалённый CI — PENDING. Следующий ID ST-07, статус TODO.


## Отчёт ST-07

ST-07 DONE · зависимость ST-05 DONE · IN_PROGRESS → REVIEW → DONE · ветка `feature/ST-07`.

В настройках можно задать ручной курс к базовой валюте и увидеть время его сохранения в часовом поясе профиля. При смене базы открывается отдельный набор курсов. Платежи и календарь показывают исходные суммы по валютам, дату и направление пересчёта, частичную оценку и недостающие валюты. Итоги включают все страницы по выбранным фильтрам. Предстоящие и просроченные планы, факт по сумме оплаты считаются отдельно. История оценивается по последним введённым курсам. Внешних запросов и новых зависимостей нет.

Изменения — `apps/subscriptions/{models,forms,fx,selectors,views,payment_views}.py`, миграция `apps/subscriptions/migrations/0004_fxrate.py`, `config/urls.py`, шаблоны `accounts/profile.html`, `subscriptions/{rates,price}.html`, `payments/{index,estimates}.html`, `static/css/base.css`, RU/EN `django.po` и `django.mo`, `tests/unit/test_fx.py`, `tests/integration/test_rates.py`, README, ADR и backlog.

T05 покрывает курс 1, JPY, HALF_UP после суммирования, крайние значения, полное и частичное отсутствие курсов, смену базы, пересчёт истории с сохранением фактов. Интеграционные тесты на PostgreSQL проверяют уникальность и ограничения пар, доступ двух владельцев, CSRF, локальный ввод, устаревшие формы, фильтры, пагинацию и число запросов.

В Windows `uv` обозначает `.tools/uv.exe`. Команды Django и pytest выполнялись через `uv run --locked --env-file .env`. Полные прогоны на общей PostgreSQL выполнены последовательно.

| Проверка | Код выхода и результат |
|---|---|
| `uv sync --locked`, `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy` | 0 у каждой |
| `python manage.py` с `check`, `makemigrations --check --dry-run`, `compilemessages -i .venv -i .tools`, `migrate --noinput`, `migrate --check`, `showmigrations subscriptions` | 0 у каждой, добавлена таблица FXRate, обновление 0003 → 0004 и чистая установка на тестовой БД |
| `pytest tests/unit/test_fx.py tests/integration/test_rates.py tests/integration/test_payment_views.py -q --tb=short` | 0, 51 тест |
| `pytest --cov --cov-report=term-missing -q --tb=short` | 0, Windows, 191 тест, покрытие 96%, модуль fx 100% |
| `pytest .tools/test_browser07.py -s -q --tb=short --show-capture=no` | 1 в песочнице, Chrome оборвал CDP при Page.enable. Повтор с доступом к Chrome — 0. RU/EN, 360/768/1440 px, переход из настроек, Tab, отклонение отрицательного значения, сохранение, расчёт на обеих страницах, без горизонтального скролла. На 360 px сохранение и просмотр проверены с отключённым JS. Временная тестовая БД и вспомогательные файлы в игнорируемом каталоге .tools. При повторе предупреждение о кэше pytest |
| `node --check static/js/ui.js`, `node --check static/js/date-picker.js` | 0 у каждой |
| `docker compose up --wait db`, `docker compose up --build --wait` | 0 у каждой, четыре healthy-сервиса. Для доступа к Docker потребовалось разрешение вне песочницы |
| `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0 у каждой, обработаны две подписки |
| `curl.exe -fsS` для локальных `/health/live`, `/health/ready` | 0 у каждой, status ok |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, 191 тест, покрытие 96% |
| `git diff --check` | 0 |

Удалённый CI — PENDING. Следующий ID ST-08, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-08

**ST-08 DONE** · ST-05, ST-06, ST-07 DONE · IN_PROGRESS → REVIEW → DONE · локальная ветка `feature/ST-08` от `117cc32`.

На обзоре видны факт с начала месяца, прогноз на 30 дней, средняя месячная стоимость, активные подписки, пробные периоды с будущей стоимостью, ближайшие платежи и просрочка. В аналитике доступны период оплат, категория, история по месяцам и категориям, прогнозы на 30 дней и 12 календарных месяцев. Источник прогноза — ожидаемые события ST-05. Оплата учитывается по локальной дате факта. Для нормализации используются действующие ревизии. Исходные валюты, ручные курсы, время обновления и частичные итоги следуют ST-07. Графики строятся по доступным HTML-таблицам с полными курсами.

Изменены представления и маршруты в `apps/core/views.py`, `config/urls.py`, расчёты, выборки и формы в `apps/subscriptions/{analytics,selectors,payment_forms}.py`, шаблоны base, dashboard, analytics и компоненты `templates/ui/`, общий CSS, локальный JS аналитики, каталоги RU/EN (.po и .mo), README, документация лицензий и backlog. Добавлен `tests/integration/test_analytics.py`. Схема БД прежняя, миграций нет. Локальная Chart.js 4.5.1 из npm с лицензией MIT в `static/vendor/`. SHA-512 архива проверен по npm. Python-зависимости и uv.lock прежние.

T06 на 10 USD каждый месяц и 120 USD каждый год с 31.01.2024 даёт 20 USD/мес., прогнозы 140 и 240 USD. После оплаты первого события на 9,50 USD факт равен 9,50 USD, прогнозы 130 и 230 USD. Тесты охватывают границы интервалов, 29 февраля, DST, все единицы и N, цену после trial, новые ревизии, отмену, паузу, архив, пропуск, просрочку, изоляцию, фильтры, округление и отсутствие курсов. Число запросов на каждой странице одинаково для одной и девяти подписок.

В Windows использован `.tools/uv.exe`, команды Django и pytest запускались через `uv run --locked --env-file .env`. Полные прогоны выполнены последовательно на отдельных тестовых БД PostgreSQL с применением миграций.

| Команда | Код выхода и результат |
|---|---|
| `uv sync --locked` | 0 с доступом к кэшу uv. Первый запуск в песочнице — 2, отказ в доступе к кэшу |
| `uv run --locked ruff check .`, `ruff format --check .`, `mypy` | 0 каждая |
| `python manage.py` с `check`, `makemigrations --check --dry-run`, `migrate --check`, `showmigrations subscriptions`, `compilemessages -i .venv -i .tools`, `findstatic vendor/chart.js-4.5.1/dist/chart.umd.min.js --first` | 0 каждая, применены 0001–0004, сборка доступна локально |
| `pytest tests/integration/test_analytics.py -q --tb=short --show-capture=no` | 0, 15 тестов |
| `pytest --cov --cov-report=term-missing -q --tb=short` | 0, Windows, 206 тестов, 96% |
| `pytest .tools/test_browser08.py -q -s --tb=short --show-capture=no` | 1 в песочнице (Chrome CDP Page.enable, Node 13). Повтор с доступом к Chrome — 0. RU/EN, 360/768/1440 px, графики, открытый список, Tab, стрелки, Enter, Escape, таблицы и фильтры без JS, без горизонтального скролла. Синтетические данные временной БД. Сценарий в игнорируемом .tools. При повторе — предупреждение о кэше pytest и Broken pipe при переходах |
| `node --check` для ui.js, date-picker.js и analytics.js | 0 каждая |
| `docker compose up --wait db`, `docker compose up --build --wait` | 0 каждая, четыре healthy-сервиса |
| `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0 каждая |
| `curl.exe -fsS` для /health/live и /health/ready | 0 каждая, status ok |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, 206 тестов, 96% |
| `git diff --check` | 0 |

При разработке устранены ошибка синтаксиса, замечания типов и Ruff, конфликт метода items с ключами, ошибка начала периода в декабре. Уточнены проверки HTML с учётом календаря формы и локального форматирования курса.

Удалённый CI — PENDING. Следующий ID ST-09, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-09

**ST-09 DONE** · ST-05 и ST-02 DONE · IN_PROGRESS → REVIEW → DONE · локальная ветка `feature/ST-09`.

В кабинете доступны настройки напоминаний за 1, 3 и 7 дней, история, фильтр непрочитанных и отметка прочтения. По выбору владельца по умолчанию действует один день в приложении, почта отключена. Учитываются только сроки после создания подписки и включения опции. После простоя берётся последний актуальный срок до дня события. В 09:00 по календарю профиля окончание пробного периода имеет приоритет над первой оплатой. Пересчёт ST-05, уведомление и постановка письма в очередь согласованы транзакцией. Повторы и обработка сбоев описаны в README и ADR.

Изменены модели и сервисы подписок, команды `run_jobs`, `worker`, добавлены `check_worker`, приложение `apps/notifications/`, настройки Django, маршруты и healthcheck Compose. Обновлены шаблоны навигации и профиля, добавлены страницы `templates/notifications/`, стили, каталоги RU/EN (.po и .mo), `tests/integration/test_notifications.py`, README, ADR и backlog. Миграции `subscriptions.0005_subscription_reminders_since` и `notifications.0001_initial` применены. Действующим подпискам задана граница с момента миграции. Зависимости и uv.lock прежние.

Проверки на PostgreSQL 17. Windows использует `.tools/uv.exe`. Для Django и тестов выполнено `uv run --locked --env-file .env`. Для pytest дополнительно указан --no-sync после синхронизации окружения. В таблице приведены коды выхода итоговых запусков.

| Команда | Код и результат |
|---|---|
| `uv sync --locked` | 0 |
| `ruff check .`, `ruff format --check .`, `mypy` | 0 каждая |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --check`, `compilemessages -i .venv -i .tools` | 0 каждая |
| `pytest tests/integration/test_notifications.py -q --tb=short -p no:cacheprovider` | 0, 19 тестов T07, включая смену часового пояса, DST, границу 09:00, активацию, паузу, оплату, catch-up, повторные запуски, ошибки SMTP, аренду, восстановление, конкуренцию, TTL, heartbeat, изоляцию и CSRF |
| `pytest --cov --cov-report=term-missing -q --tb=short -p no:cacheprovider` | 0, Windows, 225 тестов, 96%, миграции на чистой БД |
| `pytest .tools/test_upgrade09.py -q --tb=short -p no:cacheprovider` | 0, обновление с subscriptions.0004 на временной БД, сохранение существующей подписки, проверка границы и настроек |
| `pytest .tools/test_smtp09.py -q --tb=short -p no:cacheprovider` | 0, два запуска, одно письмо Mailpit, проверены Message-ID и содержимое |
| `pytest .tools/test_browser09.py -q -s --tb=short --show-capture=no -p no:cacheprovider` | 0, Chrome, RU/EN, 360/768/1440 px, настройки и уведомления с JS и без, клавиатура и отсутствие горизонтальной прокрутки |
| `docker compose up --build --wait`, `docker compose ps` | 0 каждая, все четыре сервиса healthy |
| `docker compose exec -T web python manage.py migrate --check`, `showmigrations subscriptions notifications` | 0 каждая, обе миграции применены |
| `docker compose exec -T worker python manage.py run_jobs`, `check_worker` | 0 каждая, статус success, smtp_failed=0 |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, 225 тестов, 96% |
| `git diff --check` | 0 |

При первом обращении к локальному кэшу uv песочница вернула 2, при проверке Docker без доступа к API — 1. Повторные проверки с доступом прошли. Исправлены замечания Ruff. Параллельное создание тестовой БД для Mailpit и интеграционных тестов дало 1 в первом прогоне Mailpit. Последовательный запуск прошёл. Вспомогательные проверки обновления, SMTP и браузера использовали синтетические данные и локальные сценарии в игнорируемом .tools. При навигации Chrome сервер тестов сообщал о закрытии отдельных соединений.

SMTP допускает повтор после неопределённого ответа. К сигналу очистки preview можно подключить обработчик при реализации импорта. Удалённый CI — PENDING. Следующий ID ST-10, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-10

**ST-10 DONE** · ST-02 и ST-03 DONE · IN_PROGRESS → REVIEW → DONE · ветка `feature/ST-10`, реализация `b6472ba`.

В разделе «Импорт CSV» доступны загрузка, сопоставление столбцов, постраничный предпросмотр, фильтры ошибок и совпадений, групповое решение с исключениями по строкам, явное подтверждение и история. При частичном импорте требуется согласие с числом пропусков. Поддержаны отмена предпросмотра, удаление собственной партии и защита от параллельного и повторного подтверждения. Без банковского ID совпадения требуют проверки владельца. Срок предпросмотра — 24 часа. Исходный файл обрабатывается в памяти.

Изменены `apps/imports/`, ограничение запросов аккаунта, подключение очистки ST-09, настройки и маршруты, навигация, `templates/imports/`, локальные CSS и JS, RU/EN PO и MO, тесты CSV, README, ADR и backlog. Миграция `imports.0001_initial` создаёт партии, временные строки, операции, ограничения и индексы. Проверены обновление после ST-09 и установка на чистую тестовую БД. Зависимости и lockfile прежние.

Проверки на PostgreSQL 17.12. В Windows uv доступен как `.tools/uv.exe`. Для команд Django и pytest использован `uv run --locked --env-file .env`. В таблице коды итоговых запусков.

| Команда | Код и результат |
|---|---|
| `uv sync --locked` | 0 |
| `ruff check .`, `ruff format --check .`, `mypy` | 0 каждая, 76 файлов mypy |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --plan`, `migrate --noinput`, `migrate --check`, `compilemessages -i .venv -i .tools` | 0 каждая, миграция применена |
| `pytest tests/unit/test_csv.py tests/integration/test_imports.py -q --tb=short -s -x -p no:cacheprovider` | 0, 41 тест T08/T10, включая границы файла и строк, повторы, гонки, IDOR, CSRF, TTL и удаление |
| `pytest .tools/test_browser10.py -q -s --tb=short --show-capture=no -p no:cacheprovider` | 0, Chrome, RU/EN с JS и без, 360/768/1440 px, загрузка, столбцы, клавиатура и открытый список с JS, совпадения, подтверждение, результат и удаление, проверка ширины |
| `pytest --cov --cov-report=term-missing -q --tb=short -p no:cacheprovider` | 0, Windows, 266 тестов, 96% |
| `docker compose up --build --wait`, `docker compose ps` | 0 каждая, четыре сервиса healthy |
| `docker compose exec -T web python manage.py migrate --check`, `showmigrations imports`, `docker compose exec -T worker python manage.py run_jobs`, `check_worker` | 0 каждая, сигнал очистки подключён, worker success |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short` | 0, Linux, 266 тестов, 96% |
| `git diff --check`, `git diff --cached --check` | 0 каждая |

Замер без покрытия на Windows, Python 3.14.11, PostgreSQL 17.12 в локальном Compose. Разбор, запись предпросмотра и подтверждение 20 000 синтетических строк с ID — 3,29 с при ориентире 30 с. Передача файла и время пользователя в замер не входят.

Первый `uv sync --locked` вернул 1 из-за доступа к кэшу вне песочницы, первый `docker compose ps` — 1 из-за доступа к Docker API. Повторы с доступом успешны. При разработке исправлены замечания Ruff и mypy. В первом браузерном прогоне код 1 из-за выбора кнопки раскрытия вместо отправки формы в локальном сценарии. После уточнения селектора обе локали прошли. Сценарий Chrome и синтетическая выписка находятся в игнорируемом `.tools`. При навигации сервер тестов сообщал о закрытии отдельных соединений.

Локальная проверка закончена. Удалённый CI — PENDING. Следующий ID ST-11, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-11

**ST-11 DONE** · ST-10, ST-04, ST-05 DONE · IN_PROGRESS → REVIEW → DONE · ветка `feature/ST-11`.

После подтверждения CSV в разделе «Регулярные списания» видны недельные, месячные и годовые кандидаты. Карточка показывает операции с источниками, совпавшие интервалы, медиану, диапазон, уверенность и прогноз. Можно изменить предложение и создать подписку, связать с существующей либо отклонить. Сохраняются решения и ревизии для защиты от повторного и устаревшего POST. Создание подписки и планов атомарно. Удаление партии пересчитывает оставшиеся данные и сохраняет подписки. Реальные оплаты отмечает пользователь.

Изменены `apps/imports/` (алгоритм, пересчёт, хранение, сервисы, формы, маршруты и страницы), формы и возврат из создания категории в `apps/subscriptions/`, шаблоны импорта и подписки, `static/css/base.css`, RU/EN PO и MO, тесты `tests/unit/test_detection.py` и `tests/integration/test_candidates.py`, README, ADR и backlog. Миграции `imports.0002_detection` и `0003_existing_imports` создают схему и пересчитывают подтверждённые операции ST-10. Новых зависимостей нет.

Windows, Python 3.14.11, PostgreSQL 17 в локальном Compose. Локально использованы `.tools/uv.exe`, кэш `.tools/cache`, для Django и pytest префикс `uv run --locked --env-file .env`.

| Команда | Код и результат |
|---|---|
| `uv sync --locked`, `ruff check .`, `ruff format --check .`, `mypy` | 0 каждая, 81 файл mypy |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --plan`, `migrate --noinput`, `migrate --check`, `showmigrations imports`, `compilemessages -i .venv -i .tools` | 0 каждая, обе миграции применены |
| `pytest tests/unit/test_detection.py tests/integration/test_candidates.py -q --tb=short --show-capture=no` | 0, 32 теста T09/T10, включая границы, права, дубли, гонки, откат, пересчёт и календарь |
| `pytest .tools/test_st11_db.py -s -q --tb=short -p no:cacheprovider --show-capture=no` | 0, обновление с синтетической историей ST-10 и замер на 20 000 строк |
| `pytest .tools/test_browser11.py -q -s --tb=short --show-capture=no -p no:cacheprovider` | 0, Chrome RU/EN с JS и без, 360/768/1440 px, загрузка → подтверждение → кандидат → подписка → календарь, удаление выписки, проверка ширины и раскрытых списков с клавиатуры |
| `pytest --cov --cov-report=term-missing -q --tb=short -p no:cacheprovider --show-capture=no` | 0, Windows, 298 тестов, 96%, выявление и пересчёт по 100%, представления кандидатов 95% |
| `docker compose up --build --wait`, `docker compose ps` | 0 каждая, все четыре сервиса healthy |
| `docker compose exec -T web python manage.py migrate --check`, `showmigrations imports`, `docker compose exec -T worker python manage.py run_jobs`, `check_worker` | 0 каждая, обе миграции установлены, worker success |
| Проверка через `docker compose exec -T web python -c` с urllib.request | 0, GET /health/live и /health/ready по 200 |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short --show-capture=no` | 0, Linux, 298 тестов, 96% |
| `git diff --check`, `git diff --cached --check` | 0 каждая |

Замер без покрытия от разбора CSV до завершения транзакции импорта и пересчёта на Windows — 6,49 с для 20 000 синтетических операций, 4 000 кандидатов по пять списаний. Ориентир 30 с. Передача файла и время пользователя исключены. На чистой тестовой PostgreSQL миграции применены при запуске pytest. Локальные сценарии Chrome и замера находятся в игнорируемом `.tools`. При навигации сервер тестов сообщал о закрытии отдельных соединений.

Первые запуски создания ветки (128), синхронизации uv (2) и Docker (1) столкнулись с ограничениями песочницы. Повторы с доступом успешны. При разработке исправлены конфликт имён с обработчиком спорных строк ST-10, ожидание теста об удалении при сохранении трёх дат и замечания Ruff/mypy. Поиск требует точного нормализованного названия. Одинаковые названия разных услуг требуют проверки исходных операций.

Удалённый CI — PENDING. Следующий ID ST-12, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-12

**ST-12 DONE** · ST-07, ST-09, ST-10 и ST-11 DONE · IN_PROGRESS → REVIEW → DONE · локальная ветка `feature/ST-12`.

Из настроек владелец скачивает JSON v1 или CSV подписок и платежей. Страница платежей заранее выбирает нужный формат. Для обеих операций с аккаунтом требуется текущий пароль. Удаление дополнительно требует явного согласия, завершает сеансы и удаляет данные вместе с очередью напоминаний. По решению владельца ссылка на историю ведёт к удалению отдельных партий. При этом сохраняются подписки и платежи.

Изменены `apps/accounts/{exports,forms,middleware,services,urls,views}.py`, шаблоны accounts (profile, delete), imports (index, delete), payments/index, `static/css/base.css`, RU/EN `django.po` и `django.mo`, `tests/integration/test_data.py`, README, ADR, backlog и [карта данных](privacy.md). Новых миграций и зависимостей нет.

Windows, Python 3.14.11, Django 5.2.20, PostgreSQL 17.12. Локальный uv — `.tools/uv.exe`, кэш `.tools/cache`. Команды после sync выполнялись через `uv run --locked --env-file .env`. В таблице приведены коды выхода последних прогонов.

| Команда | Код и результат |
| --- | --- |
| `uv sync --locked` | 0 |
| `ruff check .`, `ruff format --check .`, `mypy` | 0 каждая, 83 исходных файла mypy |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --check`, `compilemessages -i .venv -i .tools` | 0 каждая, схема актуальна, обе локали скомпилированы |
| `pytest tests/integration/test_data.py -q --tb=short -p no:cacheprovider --show-capture=no --durations=2` | 0, 21 проверка T10/T11, включая 20 000 синтетических операций, изоляцию, CSRF, пароль и лимиты, откат, два конкурентных удаления и worker |
| `pytest --cov --cov-report=term-missing -q --tb=short --show-capture=no -p no:cacheprovider` | 0, 319 тестов на Windows, 96%, миграции с чистой тестовой PostgreSQL |
| `pytest .tools/test_browser12.py -s -q --tb=short -p no:cacheprovider --show-capture=no` | 0, Chrome RU/EN, JS включён и отключён, 360/768/1440 px, переход из платежей, выбор с клавиатуры, история, подтверждение удаления, проверка ширины |
| `docker compose up --build --wait`, `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py check_worker` | 0 каждая, все сервисы healthy, worker success |
| `Invoke-RestMethod` для `/health/live`, `/health/ready` | 0 каждая, оба ответа ok |
| `docker compose exec -T web pytest --cov --cov-report=term-missing -q --tb=short --show-capture=no -p no:cacheprovider` | 0, Linux, 319 тестов, 96% |
| `git diff --check` | 0 |

Песочница первоначально ограничила создание ветки (128), чтение кэша uv (2), доступ к Docker (1) и соединение с Chrome (1). Повторы с разрешённым доступом успешны. Исправлены замечания Ruff и mypy. Временный сценарий Chrome находится в игнорируемом каталоге .tools. При навигации тестовый сервер отметил закрытие отдельных соединений браузером.

Проверка сессий при удалении требует чтения таблицы сессий. Письмо, уже переданное SMTP, может дойти. Оператор заполняет контактные поля и проверяет соблюдение 30-дневной политики резервных копий до публичного запуска. Удалённый CI — PENDING. Следующий ID ST-13, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-13

ST-13 · DONE. Зависимости ST-02–ST-12 и ST-02-UI DONE. Ветка `feature/ST-13`. Этапы IN_PROGRESS → REVIEW → DONE. Цель — пройти T12 и T15 для интерфейса RU/EN.

Исправлены доступное имя профиля в мобильной навигации, семантика промоблока, контраст элементов и фокус при ошибке. Поиск, сообщения пустого списка, маска даты и статус загрузки используют gettext. Суммы публичного примера учитывают язык. Исправлен выбор мышью в прокручиваемом списке. Во время чтения заголовков CSV виден статус, повторная отправка заблокирована, фокус переходит к ошибке или заголовку следующего шага. Вариант без скриптов поддерживает повторный выбор файла.

Файлы — `apps/core/views.py`, шаблоны base, home, accounts/profile, errors, imports/index, notifications/preferences и ui/date_picker, `static/css/base.css`, `static/js/{ui,date-picker}.js`, каталоги RU/EN .po/.mo. Тесты в `tests/integration/test_ui.py`, `tests/browser/`. Инструменты в pyproject.toml, uv.lock, Makefile, .dockerignore и CI. Обновлены README, ADR, уведомления о лицензиях, [чек-лист и снимки интерфейса](ui/README.md). Группа browser и локальный axe-core согласованы владельцем. Файлы axe.min.js и LICENSE совпадают с архивом npm. Миграций и изменений схемы БД нет.

Windows, Python 3.14.11, Django 5.2.20, PostgreSQL 17 и Chromium. Для uv использованы `.tools/uv.exe` и кэш `.tools/cache`. Команды выполнялись с группой browser, Django и pytest с `--env-file .env`. В таблице коды выхода последних прогонов.

| Проверка | Код и результат |
|---|---|
| `uv sync --locked`, `uv sync --locked --group browser`, `playwright install --only-shell chromium` | 0 |
| `ruff check .`, `ruff format --check .`, `mypy` | 0, строгая типизация, 84 файла |
| `python manage.py check`, `makemigrations --check --dry-run`, `compilemessages` | 0, изменения схемы отсутствуют |
| `node --check` для ui.js, date-picker.js и analytics.js, `git diff --check` | 0 |
| `pytest tests/integration/test_ui.py -q --tb=short` | 0, 6 тестов |
| `pytest --cov --cov-report=term-missing --tb=short --show-capture=no -q` | 0, 329 тестов, 96% покрытия, включая 8 браузерных сценариев |
| `docker compose up --build --wait`, `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0, проверки /health/live и /health/ready вернули 200 |

Chromium, RU/EN, 360/768/1440 px. Проверены открытые списки, клавиатура и возврат фокуса, календарь, пустые состояния, ошибки, длинные значения, отсутствие горизонтальной прокрутки, axe WCAG A/AA и best-practice. Все автоматические проверки на проверенных состояниях прошли. Вручную через Playwright в Chromium с отключёнными скриптами пройдены регистрация с подтверждением, создание категории и подписки, оплата, просмотр истории, смена языка, повторная загрузка синтетического CSV, подтверждение и удаление выписки, удаление тестового профиля. Использованы изолированная БД и почта в памяти. Проверки со скринридером и в других браузерах остаются за пределами этого прогона.

Первые прогоны выявили ошибку клика по варианту при импорте, отсутствие имени компактной ссылки на профиль и ошибку вложенности aside. При проверке ожидания CSV выяснилось, что блокировался первый список вместо кнопки отправки, а статус попадал в скрытую подсказку. Селекторы уточнены, повторные проверки успешны. Песочница ограничила запись ветки, сеть и Docker. Повторы с разрешениями прошли. Удалённый CI — PENDING. Следующий ID ST-14, статус TODO. Требуется отдельное поручение владельца.

## Отчёт ST-14

Статус IN_PROGRESS → REVIEW → DONE. Локальные критерии ST-14 выполнены. Первое изменение — `e45fcf6`. Результаты CI будут доступны после публикации владельцем.

Все зависимости ST-01–ST-13 и ST-02-UI имеют статус DONE. Ветка `feature/ST-14`. Изменений схемы, новых миграций и зависимостей приложения нет. Согласованные сканеры работают отдельно. Версии и лицензии указаны в [реестре](third-party.md), команды — в [README](../README.md#st-14--проверки-безопасности-и-устойчивости).

### Матрица §10

| ID | Проверенный сценарий и результат |
|---|---|
| T01 | Регистрация, активация, восстановление, сессии, CSRF, лимиты, Host, доверие к proxy, заголовки и cookie прошли. В app-логах Django вместо URL, query, текста ошибок и CSRF-причин сохраняются метаданные. Сервер назначает X-Request-ID. |
| T02 | CRUD, смены состояния и конкурентные редакции прошли. |
| T03 | Последовательности дат, високосный февраль, конец месяца, DST и интервалы прошли. |
| T04 | Оплата, пропуск, исправление, будущая цена и повторная материализация прошли. Два worker и два подтверждения стартуют после открытия независимых соединений PostgreSQL. Проверены одна оплата и полный горизонт. |
| T05 | Конвертация, точность, округление и неполные оценки прошли. |
| T06 | Проверены факт и прогноз, границы года, trial и суммирование до округления. |
| T07 | In-app, часовые пояса, lease, retry и сбой SMTP проверены с тестовым транспортом. |
| T08 | Размеры файла и строк, выбор колонок, повтор, конфликт и параллельное подтверждение прошли. Токен сопоставления другого владельца отклонён. Ранний HTTP 413 получил no-store. |
| T09 | Синтетические циклы, отклонение и конкурирующее принятие прошли. Подписку создаёт только явное решение. |
| T10 | Матрица сверяет имена URL приложения с Django resolver. Проверены гость, два владельца, служебные страницы, админка, CSRF, чужие и смешанные ключи, bulk, worker, отсутствие чужих данных и изменений после отказа. Чужие объекты возвращают 404. |
| T11 | Пароль и лимиты выгрузки, пробельные и управляющие префиксы CSV, отрицательный Decimal, точность JSON на 20 000 строк, удаление и откат прошли. |
| T12, T15 | Chromium, восемь сценариев на временной PostgreSQL. RU/EN, 360/768/1440, с JS и без, клавиатура, axe, действия, пустые состояния и ошибки прошли. Почта E2E в памяти. |
| T13 | В ST-14 проверены миграции с нуля в pytest, migrate --check, настройки production и локальные Compose health и worker. Production-установка и восстановление бэкапа в изолированную БД остаются частью ST-15. |
| T14 | Измерения ниже. Известных находок Critical/High по результатам проверок ST-14 нет. |

### Воспроизводимый замер T14

Windows x64, Intel Family 6 Model 154, 16 логических процессоров, Python 3.14.11, Django 5.2.20, PostgreSQL 17.12 в локальном Docker. Отдельный запуск `pytest tests/performance.py -s -q` без покрытия, один клиент Django, последовательный рендеринг без сетевого HTTP. 10 аккаунтов × 100 ежемесячных подписок. Пять прогревов, затем 50 запросов на экран. p95 — 48-е значение в отсортированной выборке. SQL измерен отдельно через CaptureQueriesContext при 5 и 100 подписках у владельца.

| GET | SQL 5 → 100 | p95, мс |
|---|---:|---:|
| /dashboard/ | 12 → 12 | 37,6 |
| /subscriptions/ | 7 → 7 | 28,7 |
| /calendar/ | 9 → 9 | 41,5 |
| /payments/ | 8 → 8 | 88,2 |
| /analytics/ | 9 → 9 | 31,3 |

Разбор 20 000 строк, предпросмотр, подтверждение и пересчёт заняли **6,98 с**. Получены 20 000 связанных операций и 4 000 кандидатов по пять еженедельных списаний. Генерация входа, передача по сети и ожидание решения исключены. Ориентиры <500 мс и ≤30 с достигнуты для этой среды и выборки. Равенство числа SQL проверяется автоматически, время сравнивается на фиксированной машине.

### Проверки и файлы

Основной код — `apps/core/{logging,middleware}.py`, `config/settings/base.py`, `apps/imports/upload.py`. Автоматизация — `scripts/{security,check_coverage}.py`, `.github/workflows/ci.yml`, Makefile, pyproject.toml, .gitignore и .dockerignore. Тесты — `tests/performance.py`, `tests/unit/{test_settings,test_monthly_cost}.py`, `tests/integration/test_{access,billing,candidates,data,imports}.py`, маркеры пакетов tests и integration. Документация — README, backlog и third-party.

Локальные команды через `.tools/uv.exe run --locked --group browser --env-file .env`. Порог сравнивается по числу строк без округления. В apps и config исключены только сгенерированные миграции по исходной настройке coverage. Отдельные группы тестов используют свежую БД pytest-django.

| Команда | Exit code и результат |
|---|---|
| `uv sync --locked --group browser`, `ruff check .`, `ruff format --check .`, `mypy`, `git diff --check` | 0, строгая типизация 91 файла |
| `python manage.py check`, `makemigrations --check --dry-run`, `migrate --check`, `compilemessages` | 0, изменений схемы нет |
| `python manage.py check --deploy --settings=config.settings.production` | 0, W004 при HSTS=0, W021 при DJANGO_HSTS_SECONDS=3600 и выключенном preload. Изолированные настройки без внешнего SMTP и домена. Строгий диагностический запуск с `--fail-level WARNING` вернул 1 на W021. Проверка TLS перед включением HSTS остаётся условием эксплуатации. |
| `pytest tests/unit --cov --cov-report=json:unit.json`, `python scripts/check_coverage.py unit.json unit` | 0, 96 тестов. Расписание 27/27, FX 37/41 (90,24%), аналитика 71/73 (97,26%), detection 47/47. Порог 85% пройден в каждом модуле. |
| Целевые pytest (доступ, настройки, загрузка, данные, гонки, unit) | 0, 161 тест, повтор доступа и настроек 6/6 |
| `pytest tests/performance.py -s -q` | 0, 1 тест на чистой БД |
| `docker compose up --build --wait`, `docker compose exec -T web python manage.py migrate --check`, `docker compose exec -T worker python manage.py run_jobs` | 0, web и worker healthy, /health/live и /health/ready по 200 |
| `pytest --cov --cov-report=term-missing --cov-report=xml --cov-report=json:full.json --junitxml=tests.xml -q`, `python scripts/check_coverage.py full.json`, проверка JUnit из CI | 0, 344/344, включая 8/8 Chromium, 2910/3015 (96,52%), порог 75% |
| `python scripts/security.py` | 0, pip-audit 2.10.0 проверил 26 закреплённых пакетов uv.lock, известных уязвимостей в отчёте нет. Gitleaks 8.24.3, история всех доступных refs и файлы рабочего дерева, 0 находок. Сумма Linux-архива из CI проверена. |

Первичные сбои устранены. Git не мог создать ветку (128), Docker (1) и uv для сканера (2) потребовали разрешений. Повторные команды прошли. Исправлены конфликт модулей тестов и тип профиля в mypy (1), порядок импортов и setattr в Ruff (1). Первая генерация временного секрета для deploy check завершилась с 1 из-за несовместимого вызова PowerShell, повтор с временными переменными окружения прошёл.

Удалённый CI — PENDING. Следующий ID ST-15, статус TODO. Требуется отдельное поручение владельца.
