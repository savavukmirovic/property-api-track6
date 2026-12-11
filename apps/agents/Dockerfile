# syntax=docker/dockerfile:1.7

# python:3.13-slim (Debian trixie) and uv 0.13.14, each pinned by its multi-arch index
# digest. OpenCV (headless) and onnxruntime need no extra Debian packages on this base.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS runtime
# The phone-home switches that agents/local_only.py forces at import, set here as well
# for a process in this image that does not import the agents package. CrewAI writes
# under HOME on import, and keeps task outputs in CREWAI_STORAGE_DIR.
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/app \
    CREWAI_STORAGE_DIR=/var/lib/agents/crewai \
    CREWAI_DISABLE_TELEMETRY=true \
    CREWAI_DISABLE_TRACKING=true \
    CREWAI_DISABLE_VERSION_CHECK=true \
    CREWAI_TRACING_ENABLED=false \
    DO_NOT_TRACK=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ORT_DISABLE_TELEMETRY=1 \
    OTEL_SDK_DISABLED=true \
    PYTHON_DOTENV_DISABLED=1
# The corpus folders belong to app: a new volume mounted there starts as the image has it.
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /home/app --create-home app \
    && install -d -o app -g app /var/lib/agents /var/lib/agents/crewai \
        /var/lib/agents/corpus /var/lib/agents/docling
WORKDIR /app
# The environment and the code belong to root: the app user can read them, not change them.
COPY --from=builder /app/.venv /app/.venv
COPY agents ./agents
COPY pipelines ./pipelines
COPY evals ./evals
USER app
CMD ["python", "-m", "agents"]
