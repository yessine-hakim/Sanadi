FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
ENV UV_HTTP_TIMEOUT=600 UV_CONCURRENT_DOWNLOADS=4

RUN apt-get update && apt-get install -y --no-install-recommends \
    libxcb1 \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /uvx /bin/

# The dependency layer depends only on the lock and the member manifests, so code edits keep it cached.
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY django_app/pyproject.toml django_app/
COPY fastapi_ai/pyproject.toml fastapi_ai/
RUN uv sync --frozen --no-dev --no-cache --package sanadi-fastapi --no-install-workspace

WORKDIR /app
COPY fastapi_ai/ .

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
