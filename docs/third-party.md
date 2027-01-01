# Сторонние компоненты

Прямые и транзитивные Python-зависимости и их точные версии хранятся в uv.lock. Файлы лицензий поставляются в дистрибутивах зависимостей (каталоги dist-info/licenses), их следует сохранять при сборке образов.

| Компонент | Источник лицензии |
|---|---|
| pip-audit 2.10.0 | [Apache-2.0](https://github.com/pypa/pip-audit/blob/v2.10.0/LICENSE) · изолированный инструмент проверки uv.lock |
| Gitleaks 8.24.3 | [MIT](https://github.com/gitleaks/gitleaks/blob/v8.24.3/LICENSE) · CLI локально и в CI |
| Python | [PSF](https://docs.python.org/3/license.html) |
| Django | [BSD-3-Clause](https://github.com/django/django/blob/main/LICENSE) |
| psycopg 3 | [LGPL-3.0](https://github.com/psycopg/psycopg/blob/master/LICENSE.txt) |
| tzdata | [Python tzdata](https://github.com/python/tzdata) |
| PostgreSQL | [PostgreSQL License](https://www.postgresql.org/about/licence/) |
| uv | [MIT/Apache-2.0](https://github.com/astral-sh/uv) |
| Mailpit | [MIT](https://github.com/axllent/mailpit/blob/develop/LICENSE) |
| Ruff | [MIT](https://github.com/astral-sh/ruff/blob/main/LICENSE) |
| mypy | [MIT](https://github.com/python/mypy/blob/master/LICENSE) |
| django-stubs | [MIT](https://github.com/typeddjango/django-stubs/blob/master/LICENSE.txt) |
| pytest, pytest-django, pytest-cov | [pytest](https://github.com/pytest-dev/pytest), [pytest-django](https://github.com/pytest-dev/pytest-django), [pytest-cov](https://github.com/pytest-dev/pytest-cov) |
| coverage.py | [Apache-2.0](https://github.com/nedbat/coveragepy/blob/master/LICENSE.txt) |
| Playwright Python 1.66.1 | [Apache-2.0](https://github.com/microsoft/playwright-python/blob/main/LICENSE) · группа `browser` для тестов, Chromium устанавливается отдельно |
| greenlet 3.5.6 | [MIT и PSF-2.0](https://github.com/python-greenlet/greenlet/blob/master/LICENSE) · зависимость Playwright |
| axe-core 4.10.3 | [MPL-2.0](../tests/browser/vendor/axe-core-4.10.3/LICENSE) · [npm 4.10.3](https://registry.npmjs.org/axe-core/-/axe-core-4.10.3.tgz), файлы `axe.min.js` и `LICENSE` из архива, только в тестах |
| Chart.js 4.5.1 | [MIT](../static/vendor/chart.js-4.5.1/LICENSE.md) · [npm 4.5.1](https://registry.npmjs.org/chart.js/-/chart.js-4.5.1.tgz), локальная сборка `dist/chart.umd.min.js` |

Перед публичным релизом проверить полный список лицензий зависимостей и сохранить лицензионные уведомления поставляемых компонентов.
