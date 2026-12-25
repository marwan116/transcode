# Images and builds

Part of [Stage 5](../05-delivery.md). Phase P2. Needs [packaging.md](packaging.md).

## Goal

Each service gets its own image. It holds Python, the service's `.venv` and nothing else it doesn't use. Its packages come from `uv.lock`, and only the services a change affects are rebuilt.

## Images

| Image | Base target | Services |
|---|---|---|
| `transcode/api` | `web` | API |
| `transcode/ui` | `web` | UI |
| `transcode/splitter` | `media` (+ ffmpeg) | splitter |
| `transcode/worker` | `media` | worker |
| `transcode/finalizer` | `media` | finalizer |

Registry: `{region}-docker.pkg.dev/{ops_project}/transcode/{service}`. Tag: the full git SHA. Deploys always use the digest (`@sha256:…`), never a tag.

## Dockerfile

```dockerfile
# ---- build: make /app/.venv for one service, from uv.lock ----
FROM python:3.12-slim-bookworm@sha256:<digest> AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
ARG PACKAGE
WORKDIR /app

# Layer 1: third-party packages only; cached until uv.lock changes
COPY pyproject.toml uv.lock ./
COPY libs/contracts/pyproject.toml libs/contracts/
COPY libs/adapters/pyproject.toml libs/adapters/
COPY services/api/pyproject.toml services/api/
COPY services/ui/pyproject.toml services/ui/
COPY services/splitter/pyproject.toml services/splitter/
COPY services/worker/pyproject.toml services/worker/
COPY services/finalizer/pyproject.toml services/finalizer/
RUN uv sync --frozen --no-dev --no-install-workspace --package transcode-${PACKAGE}

# Layer 2: the service and the libs it uses, as copies
COPY libs ./libs
COPY services ./services
RUN uv sync --locked --no-dev --no-editable --package transcode-${PACKAGE}

# ---- runtime bases ----
FROM python:3.12-slim-bookworm@sha256:<digest> AS web
RUN useradd --create-home --uid 1000 app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8080

FROM web AS media
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
USER app

# ---- final targets: the build picks one with --target ----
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
```

The image sets `APP` itself, so Terraform no longer needs to.

Rules:

- The base image and uv are pinned. Renovate bumps them ([upgrades.md](upgrades.md)).
- ffmpeg is in the runtime base, because the services run it. The build stage is thrown away.
- The runtime has no uv, no source tree and no lockfile. Only `/app/.venv` crosses stages, at the same path, on the same base.

## Which services to build

`scripts/affected.py BASE_SHA HEAD_SHA` prints the services to rebuild.

```
changed path                      → services
services/<s>/**                   → s
libs/<lib>/**                     → every service whose package depends on <lib>
uv.lock, pyproject.toml (root)    → all five
Dockerfile, cloudbuild.yaml       → all five
docs/**, evals/**, infra/**       → none (infra goes through Terraform)
```

It reads the member `pyproject.toml` files to find who depends on whom, so it follows the workspace graph without a hand-kept list.

## Build

Cloud Build does every build, from `make` and from CI, so there is one way to build.

```bash
gcloud builds submit --config cloudbuild.yaml --project OPS_PROJECT \
  --substitutions _SERVICE=worker,_TARGET=media-final,_TAG=$GIT_SHA .
```

`cloudbuild.yaml` builds with BuildKit, reuses the previous image as cache (`--cache-from`), pushes `:$_TAG`, and writes the pushed digest to the build's output so the release can record it.

## Registry cleanup

Artifact Registry cleanup policies on the `transcode` repository:

- Keep the 20 most recent versions of each image.
- Delete untagged versions older than 30 days.

## Evals (gate)

- `evals/test_affected.py`: the path table above, case by case.
- `evals/test_image.py` (marker `image`), run against each built image:
  - `import <module>` resolves under `/app/.venv/lib/python3.12/site-packages`;
  - `/app/libs`, `/app/services` and `/bin/uv` don't exist;
  - `ffmpeg -version` works in media images and fails in web images;
  - the process runs as uid 1000.
- `make deploy ENV=dev` with per-service images, then `make verify`, passes.

## Decisions

1. **One image per service.** A UI change no longer restarts the pipeline, and the API and UI stop carrying ffmpeg.
2. **Cloud Build for every build.** Laptop and CI builds can't drift apart.
3. **Rebuild by dependency, not by guess.** `affected.py` derives the list from the packages, and a lockfile change rebuilds everything.
