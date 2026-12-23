FROM python:3.14.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /usr/local/bin/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
RUN groupadd --system subtrack && useradd --system --gid subtrack --create-home subtrack
COPY --chown=subtrack:subtrack pyproject.toml uv.lock README.md ./
RUN uv sync --locked && chown -R subtrack:subtrack /app
COPY --chown=subtrack:subtrack . .
ENV PATH="/app/.venv/bin:$PATH"
USER subtrack
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]
