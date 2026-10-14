FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /uvx /bin/

# The dependency layer depends only on the lock and the member manifests, so code edits keep it cached.
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY django_app/pyproject.toml django_app/
COPY fastapi_ai/pyproject.toml fastapi_ai/
RUN uv sync --frozen --no-dev --no-cache --package sanadi-django --no-install-workspace

WORKDIR /app
COPY django_app/ .
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput

EXPOSE 8000

# Threads, not one sync worker: a document upload waits on OCR for up to minutes and must not block the API.
CMD ["gunicorn", "core.wsgi:application", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--workers", "2", "--threads", "8", "--timeout", "600", "--graceful-timeout", "620"]
