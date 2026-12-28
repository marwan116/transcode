# One image per service, from uv.lock. Build from the repo root; cloudbuild.yaml passes:
#   --build-arg PACKAGE=api|ui|splitter|worker|finalizer
#   --target web-final (api, ui) | media-final (splitter, worker, finalizer)
# Only /app/.venv crosses from build to runtime, at the same path and on the same base.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

# ---- build: /app/.venv for one service ----
FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
ARG PACKAGE
WORKDIR /app

# Layer 1: third-party packages only, cached until uv.lock or a pyproject.toml changes.
COPY pyproject.toml uv.lock ./
COPY libs/contracts/pyproject.toml libs/contracts/
COPY libs/adapters/pyproject.toml libs/adapters/
COPY services/api/pyproject.toml services/api/
COPY services/ui/pyproject.toml services/ui/
COPY services/splitter/pyproject.toml services/splitter/
COPY services/worker/pyproject.toml services/worker/
COPY services/finalizer/pyproject.toml services/finalizer/
RUN uv sync --locked --no-dev --no-install-workspace --package transcode-${PACKAGE}

# Layer 2: the service and the libs it uses, installed as copies in site-packages.
COPY libs ./libs
COPY services ./services
RUN uv sync --locked --no-dev --no-editable --package transcode-${PACKAGE}

# ---- runtime bases ----
FROM ${PYTHON_IMAGE} AS web
RUN useradd --create-home --uid 1000 app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8080

# The services run ffmpeg, so it lives in the runtime, not the build stage.
FROM web AS media
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
USER app

# ---- final targets ----
FROM web AS web-final
ARG PACKAGE
ENV APP=${PACKAGE}
COPY --from=build /app/.venv /app/.venv
CMD ["sh", "-c", "uvicorn ${APP}.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]

FROM media AS media-final
ARG PACKAGE
ENV APP=${PACKAGE}
COPY --from=build /app/.venv /app/.venv
CMD ["sh", "-c", "uvicorn ${APP}.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
