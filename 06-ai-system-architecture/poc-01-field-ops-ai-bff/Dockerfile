# syntax=docker/dockerfile:1.7
# Build from the REPO ROOT (the BFF depends on the workspace package `labkit` and root uv.lock):
#   docker build -f 06-ai-system-architecture/poc-01-field-ops-ai-bff/Dockerfile -t field-ops-bff .

FROM python:3.13-slim-bookworm AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
RUN pip install --no-cache-dir "uv==0.11.*"
WORKDIR /src
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package poc-01-field-ops-ai-bff

FROM python:3.13-slim-bookworm AS runtime
RUN groupadd --system app && useradd --system --gid app --home /app app
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    SQLITE_DB_PATH=/tmp/bff.sqlite3
USER app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health',timeout=2)"
# AUTH_JWT_SECRET and provider keys come from the runtime (Cloud Run secrets / k8s secrets),
# never from the image. The app refuses to start without AUTH_JWT_SECRET.
CMD ["sh", "-c", "exec uvicorn field_ops_bff.app:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers"]
