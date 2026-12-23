# SubTrack

SubTrack — веб-приложение для персонального учёта регулярных платежей. ST-01 завершён, фундамент MVP готов. Локальные проверки пройдены на Windows и в Linux-контейнере, GitHub Actions прошёл в [PR №1](https://github.com/MmGrand/SubTrackPython/pull/1).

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

Web применяет миграции при старте. Worker вызывает `run_jobs` каждые 60 секунд и на этапе ST-01 проверяет доступность БД. SMTP направлен в Mailpit. Порты опубликованы только на loopback.

Проверка из PowerShell:

```powershell
(Invoke-WebRequest -UseBasicParsing http://localhost:8000/health/ready).StatusCode
docker compose exec -T web python manage.py migrate --check
docker compose exec -T worker python manage.py run_jobs
docker compose exec -T web pytest --cov --cov-report=term-missing
docker compose down
```

`docker compose down` сохраняет том базы данных.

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

Миграции приложения accounts создают кастомного пользователя до первой миграции остальных моделей. Регистрация, подтверждение email, профиль и пользовательская навигация запланированы в ST-02. Production-настройки требуют отдельного окружения с секретами; production-развёртывание относится к ST-15.

## CI

Workflow `.github/workflows/ci.yml` запускает проверки и Compose smoke на pull request и push в `main`. После первой публикации владелец включает защиту `main` в GitHub Settings → Rules → Rulesets: обязательный review PR, обязательные checks `checks` и `compose-smoke`, запрет force push и удаления ветки.

## English

SubTrack is a personal recurring-payment tracker under development. ST-01 provides the Django foundation, PostgreSQL, a development Compose stack with Mailpit, a database-checking worker and CI.

Create a local `.env` with unique generated values as shown above, then run `docker compose up --build --wait`. Open http://localhost:8000/ and http://localhost:8000/health/ready. Use `make checks` or the explicit uv commands above. Python 3.14.11 and dependencies are locked. Current scope and verification status are recorded in [the backlog](docs/backlog.md).

## Лицензия

MIT — [LICENSE](LICENSE). Условия сторонних зависимостей приведены в их лицензионных метаданных и файлах лицензий. См. [уведомления](docs/third-party.md).
