# SubTrack

SubTrack — веб-приложение для персонального учёта регулярных платежей. Реализованы каркас проекта (ST-01), аккаунты с персональными настройками (ST-02), модели подписок и справочники (ST-03), управление подписками и категориями (ST-04), расписание и учёт платежей (ST-05), календарь и история оплат (ST-06). Результаты проверок и статус задач приведены в [backlog](docs/backlog.md).

Требования: [ТЗ](docs/spec.md), [backlog](docs/backlog.md), [ADR](docs/adr.md).

## Локальный запуск (Docker)

Требуются Git, Docker Desktop или Docker Engine с Compose v2 и доступ к реестрам образов.

Создайте локальный `.env` с индивидуальными секретами. PowerShell:

```powershell
Copy-Item .env.example .env
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$keyBytes = New-Object byte[] 48
$passwordBytes = New-Object byte[] 32
$rng.GetBytes($keyBytes)
$rng.GetBytes($passwordBytes)
$rng.Dispose()
$key = [Convert]::ToBase64String($keyBytes)
$password = [Convert]::ToBase64String($passwordBytes)
$config = (Get-Content .env -Raw).Replace('DJANGO_SECRET_KEY=', "DJANGO_SECRET_KEY=$key")
$config = $config.Replace('POSTGRES_PASSWORD=', "POSTGRES_PASSWORD=$password")
[IO.File]::WriteAllText((Join-Path $PWD '.env'), $config, [Text.UTF8Encoding]::new($false))
docker compose up --build --wait
```

Для Bash:

```bash
cp .env.example .env
sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(openssl rand -hex 48)|" .env
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 32)|" .env
docker compose up --build --wait
```

Генерируйте файл один раз для нового окружения. Существующий `.env` и пароль работающей БД сохраняйте.

- Приложение — http://localhost:8000/
- Liveness — http://localhost:8000/health/live
- Readiness — http://localhost:8000/health/ready
- Mailpit — http://localhost:8025/

Web применяет миграции при старте. Worker вызывает `run_jobs` каждые 60 секунд и продлевает расписания активных подписок. SMTP направлен в Mailpit. Порты опубликованы только на loopback.

## Аккаунты и настройки (ST-02)

1. Откройте приложение, выберите язык и зарегистрируйтесь с тестовым email.
2. Откройте письмо в Mailpit на http://localhost:8025/ и перейдите по ссылке подтверждения. Введите пароль, выбранный при регистрации.
3. Войдите в личный кабинет. В настройках можно выбрать RU/EN, часовой пояс IANA и одну из десяти валют. По умолчанию используются выбранный при регистрации язык, UTC и RUB.
4. Для восстановления пароля на странице входа запросите ссылку, откройте письмо в Mailpit и установите новый пароль. Если почта ещё не подтверждена, запросите новую ссылку подтверждения и завершите активацию.
5. Проверьте выход и переход к странице входа при попытке открыть `/dashboard/` или `/settings/` без сессии.

Ссылки подтверждения и сброса пароля действуют один час. Успешное подтверждение и изменение пароля делают использованную ссылку недействительной. Приложение ограничивает POST-запросы регистрации, входа, повторной отправки и подтверждения ссылок, восстановления пароля в PostgreSQL. Лимиты на каждое действие составляют 30 попыток с одного IP и пять для комбинации IP с адресом аккаунта или идентификатором пользователя за фиксированное окно 15 минут. При превышении возвращается HTTP 429 с `Retry-After`. В развёртывании за reverse proxy настройка определения адреса клиента относится к ST-15.

Основные формы работают без JavaScript. Для ручной проверки адаптивности в Chrome или Edge используйте режим эмуляции 360 × 800 и 1440 × 900, выполните регистрацию, подтверждение, вход, смену настроек, выход и восстановление пароля с Mailpit. Проверьте, что форма полностью помещается по ширине и поля доступны с клавиатуры.

Проверка из PowerShell:

```powershell
(Invoke-WebRequest -UseBasicParsing http://localhost:8000/health/ready).StatusCode
docker compose exec -T web python manage.py migrate --check
docker compose exec -T worker python manage.py run_jobs
docker compose exec -T web pytest --cov --cov-report=term-missing
docker compose down
```

`docker compose down` сохраняет том базы данных.

## Модели подписок и справочники (ST-03)

Миграция `subscriptions.0001_initial` создаёт таблицы категорий, каталога, подписок, ревизий расписания и событий оплаты. Миграция `0002_interval_and_amount_guards` уточняет проверку целого интервала и допустимых сумм. Для загрузки десяти нейтральных записей в локальный каталог после миграций выполните одну из команд в выбранном окружении.

```powershell
docker compose exec -T web python manage.py loaddata catalog_services
```

```powershell
uv run --locked --env-file .env python manage.py loaddata catalog_services
```

Фикстура содержит только описания сервисов и ключи локальных иконок. Повторная загрузка восстанавливает исходные поля десяти записей по UUID, включая признак активности. Для сохранения правок оператора загружайте её один раз. В `/admin/` сотрудники с правами Django могут добавлять, редактировать и отключать сервисы. Личные данные доступны сотруднику только для чтения в пределах собственного аккаунта.

## Подписки и категории (ST-04)

После обновления запустите `docker compose up --build --wait`. Вне Compose примените миграцию `subscriptions.0003_replaced_revision` командой `uv run --locked --env-file .env python manage.py migrate`.

1. Создайте категорию в [настройках](http://127.0.0.1:8000/settings/categories/). Задайте название и цвет. Архивная категория остаётся у прежних подписок, её имя по-прежнему занято.
2. Откройте [подписки](http://127.0.0.1:8000/subscriptions/) и нажмите «Новая подписка». Укажите своё название, категорию, стоимость и цикл. Выбор из каталога необязателен. Для пробного периода укажите дату его окончания и ту же дату первого списания.
3. В списке доступны поиск по названию, категория, статус, сортировка по первому списанию или цене и страницы по 25 записей. Цена сортируется по числу в исходной валюте. Архив открывается через фильтр статуса.
4. В карточке измените цену и задайте дату вступления условий в силу. Можно выбрать сегодня или будущую дату по часовому поясу профиля. При смене цены сохраните исходное первое списание. История показывает и будущие условия, и все правки на одну дату. Чтобы исправить запланированную цену, откройте нужную запись истории.
5. Подтвердите паузу, затем возобновите подписку с новой датой первого списания. Отменённую подписку можно возобновить аналогично. Архив доступен для чтения. Пауза, отмена и архив аннулируют ожидающие события с локального сегодня, сохраняя прежние долги и подтверждённые операции.

Введите восемь цифр подряд: `29022028` превратится в `29.02.2028` в русском интерфейсе. При вставке принимается и дата в формате `2028-02-29`. Год указывайте четырьмя цифрами. Для выбора даты нажмите на значок календаря. Alt+↓ открывает календарь, стрелки перемещают фокус по дням и неделям, Page Up и Page Down меняют месяц, с Shift — год. Enter выбирает дату, Escape закрывает окно. «Сегодня» учитывает часовой пояс профиля. При отключённом JavaScript остаётся встроенный выбор даты браузера.

Формы работают без JavaScript. Для проверки запустите `uv run --locked --env-file .env pytest tests/integration/test_subscription_views.py`.

## Расписание и учёт платежей (ST-05)

При создании подписки, изменении условий и возобновлении сервис формирует план до локального сегодня + 366 дней включительно. Для подписки с датой 31 января следующие списания приходятся на последний день февраля и 31 марта. До окончания пробного периода начислений нет. При первом запуске для существующих подписок без ревизий начальные условия фиксируются с локальной даты запуска.

Для разового продления расписаний запустите `docker compose exec -T worker python manage.py run_jobs`. Команда выводит количество обработанных подписок. Повторный запуск сохраняет идентификаторы событий. При остановке worker свыше горизонта следующий запуск восполнит пропущенные даты активного цикла. Просроченный план требует явного действия пользователя.

Сервисы `apps.subscriptions.payments` принимают владельца и UUID подписки. Для `mark_paid`, `skip` и `correct_payment` передайте UUID события. Для исправления требуется `confirmed=True`. Для `record_past_payment` укажите прошедшую плановую дату. Сумма оплаты передаётся как `Decimal` в валюте события, время — с часовым поясом. Историю выбирает `selectors.payment_history` по плановой дате или по времени оплаты (`by_payment=True`) в локальном интервале `[start, end)`.

Проверка на PostgreSQL — `uv run --locked --env-file .env pytest tests/unit/test_schedule.py tests/integration/test_billing.py tests/integration/test_worker.py`.

## Календарь и платежи (ST-06)

Откройте [календарь](http://127.0.0.1:8000/calendar/) и выберите месяц стрелками или параметром `?month=YYYY-MM`. Число под датой показывает количество событий с учётом фильтров. Нажмите дату, чтобы открыть все платежи за этот день. В карточке подписки ссылка «Платежи» открывает её расписание и историю.

Для запланированного или просроченного события выберите «Отметить оплату», проверьте фактическую сумму в валюте события, дату и время по часовому поясу профиля. Подтвердите оплату. Чтобы закрыть событие без расхода, отдельно подтвердите пропуск. Плановая сумма и дата сохраняются. Повторная отправка формы сохраняет первый результат.

На [странице платежей](http://127.0.0.1:8000/payments/) фильтры по умолчанию используют плановую дату. «История оплат» показывает только оплаченные события по времени оплаты, включая обе выбранные локальные даты. В списке 25 записей на страницу. Фильтры и подтверждения работают без JavaScript.

Проверка — `uv run --locked --env-file .env pytest tests/integration/test_payment_views.py`. Для проверки в браузере создайте ежемесячную подписку на ближайшее 31 января в пределах расписания. Проверьте переход на 28 или 29 февраля и 31 марта, отметьте оплату, откройте историю и найдите запись по фактической дате.

## Курсы валют (ST-07)

После обновления примените миграцию `subscriptions.0004_fxrate` командой `uv run --locked --env-file .env python manage.py migrate` или запустите `docker compose up --build --wait`. Откройте «Настройки» → «Курсы валют» (`/settings/rates/`). При базе RUB в строке EUR укажите, сколько рублей стоит один евро, и сохраните курс. Допустимо до восьми знаков после запятой. Дата обновления выставляется автоматически и отображается в часовом поясе профиля. У каждой базовой валюты свой набор курсов. После возврата к прежней базе снова доступны сохранённые для неё значения.

Календарь и платежи показывают итоги по всей отфильтрованной выборке. Предстоящие планы, просроченные планы и фактические оплаты считаются отдельно. Видны исходные суммы по валютам, применённые курсы и даты. Если курса нет, ссылка ведёт к первой недостающей паре. При наличии только части курсов показана известная часть. Для истории применяется последний ручной курс. Изменение курса пересчитывает оценку и сохраняет исходные данные платежей.

Проверка T05 — `uv run --locked --env-file .env pytest tests/unit/test_fx.py tests/integration/test_rates.py tests/integration/test_payment_views.py`.

## Обзор и аналитика (ST-08)

На [обзоре](http://127.0.0.1:8000/dashboard/) видны оплаты с начала месяца, прогноз на 30 дней, средняя месячная стоимость, активные подписки и пробные периоды. Из ближайших и просроченных платежей можно перейти в подписку или к событию. До первой платной даты пробный период показан отдельно с будущей ценой.

В [аналитике](http://127.0.0.1:8000/analytics/) выберите даты фактической оплаты и категорию. По умолчанию период начинается с первого дня месяца 11 месяцев назад и заканчивается сегодня. Обе границы включены в часовом поясе профиля. Категория применяется ко всему отчёту, включая историю архивных записей. Расходы группируются по месяцу оплаты и текущей категории подписки. Таблицы и фильтры работают без JavaScript. Для графиков используются только группы с полным набором курсов.

Прогноз суммирует ожидаемые списания с локального сегодня за 30 дней и 12 календарных месяцев. Верхняя граница исключена, 29 февраля переходит в 28 февраля. Оплаты учитываются по фактической сумме и времени. Пропущенные и аннулированные события исключены, просрочка показана отдельно. Средняя месячная стоимость учитывает действующий тариф и интервал N. Для дней и недель используется 365,2425 дня в году. Пересчёт в базовую валюту использует последние ручные курсы. Округление выполняется после суммирования.

Пример T06 для 10 USD в месяц и 120 USD в год с первой датой 31.01.2024 даёт 20 USD в среднем за месяц, 140 USD за 30 дней с учётом 29 февраля и 240 USD за 12 месяцев. Проверка — `uv run --locked --env-file .env pytest tests/integration/test_analytics.py`. Миграций ST-08 нет.

## Разработка через uv

Установите [uv](https://docs.astral.sh/uv/getting-started/installation/) версии 0.14.0. Python 3.14.11 закреплён в `.python-version`. Создайте `.env` по инструкции выше.

Если uv уже установлен локально в `.tools` (как в окружении разработки ST-01), для текущей сессии PowerShell можно использовать:

```powershell
$env:PATH = "$(Join-Path $PWD '.tools');$env:PATH"
$env:UV_CACHE_DIR = Join-Path $PWD '.tools/cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PWD '.tools/python'
```

```powershell
uv python install 3.14.11
uv sync --locked
docker compose up -d --wait db mailpit
uv run --locked --env-file .env python manage.py migrate
uv run --locked --env-file .env python manage.py runserver
```

При запуске вне Docker PostgreSQL доступен на 127.0.0.1:5432, SMTP Mailpit на 127.0.0.1:1025. За порт 8000 отвечает один выбранный web-процесс.

Полный набор проверок:

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked --env-file .env python manage.py check
uv run --locked --env-file .env python manage.py makemigrations --check --dry-run
uv run --locked --env-file .env pytest --cov --cov-report=term-missing
```

На Unix с Make используйте `make checks`, `make up`, `make down`. Для тестов требуется настоящая PostgreSQL; pytest-django создаёт отдельную тестовую базу. В CI применяется собственный контейнер PostgreSQL.

При изменении переводов обновите `.po` и скомпилируйте каталоги через `uv run --locked --env-file .env python manage.py compilemessages` (нужен GNU gettext). Скомпилированные `.mo` входят в репозиторий.

Миграции приложения accounts создают кастомного пользователя до первой миграции остальных моделей. Миграция `0002_ratelimitbucket_profile` добавляет профиль, в том числе для уже существующих пользователей, и счётчики ограничения запросов. PostgreSQL-тесты автоматически создают отдельную чистую БД. Production-настройки требуют отдельного окружения с секретами. Production-развёртывание относится к ST-15.

## Интерфейс

Страницы используют общий шаблон [base.html](templates/base.html), локальные [стили](static/css/base.css), [иконки](static/img/icons.svg) и [элементы управления](static/js/ui.js). Правила для новых экранов закреплены в [AGENTS.md](AGENTS.md). Визуальный ориентир — [SubsMate на Dribbble](https://dribbble.com/shots/25746419--SubsMate-Smart-Subscription-Management-Dashboard).

Гостевая главная иллюстрирует учёт платежей на шести вымышленных подписках. Попробуйте выбрать категорию, найти подписку через Ctrl+K или раскрыть строку с датой списания. С отключённым JavaScript видны все строки примера и доступны обычные формы Django. Для проверки настроек откройте список часовых поясов, введите часть названия города, выберите вариант стрелками и Enter, сохраните настройки. Escape закрывает список без изменения выбранного значения.

## CI

Workflow `.github/workflows/ci.yml` запускает проверки и Compose smoke на pull request и push в `main`. После первой публикации владелец включает защиту `main` в GitHub Settings → Rules → Rulesets: обязательный review PR, обязательные checks `checks` и `compose-smoke`, запрет force push и удаления ветки.

## English

SubTrack is a personal recurring-payment tracker under development. ST-01 provides the Django foundation, PostgreSQL, a development Compose stack with Mailpit, a scheduling worker and CI. ST-02 adds email signup and verification, sign-in/sign-out, password recovery, a dashboard empty state and RU/EN profile settings with an IANA time zone and base currency.

Create a local `.env` with unique generated values as shown above, then run `docker compose up --build --wait`. Open http://localhost:8000/ and http://localhost:8000/health/ready. Use `make checks` or the explicit uv commands above. Python 3.14.11 and dependencies are locked. Current scope and verification status are recorded in [the backlog](docs/backlog.md).

Create an account using a synthetic email, open the verification message in Mailpit at http://localhost:8025/, and confirm with your chosen password. Sign in, update your settings, sign out, and use the password recovery form to request a reset email. Both links expire after one hour. All account forms work with JavaScript disabled.

ST-03 adds categories, a shared service catalog, subscriptions, schedule revisions and billing occurrences. After migration, run `docker compose exec -T web python manage.py loaddata catalog_services` or `uv run --locked --env-file .env python manage.py loaddata catalog_services`. Reloading restores the same ten UUIDs and overwrites their fields, including activation flags. The fixture contains no prices or personal records. Staff with Django permissions can maintain the catalog at `/admin/` and view their own subscription data in read-only mode.

ST-04 adds personal subscriptions at `/subscriptions/` and categories at `/settings/categories/`. Apply migration `subscriptions.0003_replaced_revision` with `python manage.py migrate` in the configured environment. Create a category, add a subscription, then edit its price or schedule starting today or later in your profile time zone. The history includes pending changes and every replacement for the same date. Use the status filter to view the read-only archive. Paused and canceled subscriptions can resume with a new first paid date. The forms work without JavaScript.

Type eight digits (e.g. `02292028` for `02/29/2028`) or paste an ISO date such as `2028-02-29`. Use a four-digit year. Open the calendar with its button or Alt+Down. Use the arrow keys to navigate, Page Up/Down to change month, Shift+Page Up/Down to change year, Enter to select and Escape to dismiss. Today follows your profile time zone. Native date inputs work without JavaScript.

ST-05 generates due dates through the owner's local today + 366 days inclusive. The worker runs every 60 seconds. Run `docker compose exec -T worker python manage.py run_jobs` to catch up manually. Past pending charges remain overdue until explicitly paid or skipped. The services in `apps.subscriptions.payments` record actual amounts as Decimal and timestamps in UTC. Corrections require explicit confirmation. Use `selectors.payment_history` with local date boundaries and an exclusive end date.

ST-06 adds a monthly calendar at `/calendar/?month=YYYY-MM`. Choose a date with a payment count to see the day's events. Open `/payments/` to filter by subscription, status and inclusive dates. The schedule uses due dates. Payment history uses the time paid in your profile time zone. To mark a pending or overdue payment as paid, confirm the actual amount in its original currency and the local date and time. Confirm a skip to close the event without recording an expense. Both flows work with JavaScript disabled.

ST-07 adds manual rates at Settings → Exchange rates (`/settings/rates/`). Apply `subscriptions.0004_fxrate` with `python manage.py migrate`. Enter the cost of one source unit in your base currency, with up to eight decimal places. Save each pair separately. The update time follows your profile time zone. Switching back to a previous base restores its rates. Payments and Calendar show original subtotals, missing currencies and estimates for all filtered rows across pages. Upcoming, overdue and paid amounts are separate. Past payments use the latest manual rates. A partial estimate covers only currencies with a known rate.

ST-08 adds Overview (`/dashboard/`) and Analytics (`/analytics/`). The dashboard shows payments this month, upcoming and overdue charges, active subscriptions and trials. Dates filter actual payments by local payment time, including both endpoints. The default covers the current month to date and the preceding eleven months. The category filter applies to the whole report, using each subscription’s current category. Tables and filters work without JavaScript. Local Chart.js charts use only fully convertible groups.

Forecasts sum pending charges from today for 30 local dates and 12 calendar months, excluding the end boundary and listing overdue amounts separately. The monthly average uses active prices, billing intervals and 365.2425 days per year. Trials show the upcoming price separately until the first paid date. Original amounts and missing rates remain visible. Estimates use the latest manual rates. No schema change is required. Run `uv run --locked --env-file .env pytest tests/integration/test_analytics.py` for T06.

## Лицензия

MIT — [LICENSE](LICENSE). Условия сторонних зависимостей приведены в их лицензионных метаданных и файлах лицензий. См. [уведомления](docs/third-party.md).
