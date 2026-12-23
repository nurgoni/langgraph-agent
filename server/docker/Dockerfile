# syntax=docker/dockerfile:1
# Satu Dockerfile, tiga target, build context = root repo (butuh library dan server, ADR 0008):
#   docker build -f server/docker/Dockerfile --target service -t agent-service .
#   docker build -f server/docker/Dockerfile --target sandbox-runner -t agent-service-sandbox-runner .
#   docker build -f server/docker/Dockerfile --target ui -t agent-service-ui .
# `service` dan `sandbox-runner` meng-install package server (`agent-service-api`) beserta library;
# `ui` hanya library dengan extra `ui`, jadi image UI tanpa LangGraph dan tanpa FastAPI.

ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS base
# Versi uv sama dengan yang menulis uv.lock (lihat CI).
COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --create-home --uid 10001 app
# Metadata kedua anggota workspace dibutuhkan uv untuk membaca uv.lock, termasuk oleh target ui.
COPY pyproject.toml uv.lock README.md ./
COPY server/pyproject.toml ./server/

FROM base AS service
# Dependency dulu, supaya layer ini tetap ter-cache selama uv.lock tidak berubah.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package agent-service-api
COPY src ./src
COPY server/src ./server/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package agent-service-api
# Titik mount volume artifact (F35). Volume baru mewarisi pemilik folder ini dari image.
RUN mkdir -p /app/data/artifacts && chown app:app /app/data/artifacts
USER app
# DATABASE_URL diberikan compose. Migrasi: `python -m agent_service.run_migrate` (service migrate).
ENV HOST=0.0.0.0 \
    PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=10 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8080/health', timeout=2)"]
CMD ["python", "-m", "agent_api.run_service"]

FROM base AS sandbox-runner
# Service `sandbox-runner` (F37): satu-satunya container yang me-mount docker.sock. Berjalan
# sebagai root karena izin socket Docker; tidak punya port di host.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package agent-service-api
COPY src ./src
COPY server/src ./server/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package agent-service-api
ENV HOST=0.0.0.0 \
    PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=10 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8080/health', timeout=2)"]
CMD ["python", "-m", "agent_api.sandbox_runner.run"]

FROM base AS ui
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package agent-service --extra ui
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package agent-service --extra ui
USER app
ENV AGENT_URL=http://agent-service:8080 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
EXPOSE 8501
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=10 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=2)"]
CMD ["streamlit", "run", "src/agent_service/ui/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
