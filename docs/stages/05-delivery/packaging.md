# Packaging: a uv workspace

Part of [Stage 5](../05-delivery.md). Phase P1.

## Goal

Each lib and service becomes a package that declares only what it imports. One `uv.lock` pins all of them. Code is found because it is installed, not because a path list names it.

## Layout

```
pyproject.toml                  root: virtual, lists members, dev tools, pytest config
uv.lock                         one resolution for every member
libs/contracts/pyproject.toml   transcode-contracts  → module contracts
libs/adapters/pyproject.toml    transcode-adapters   → module adapters
services/api/pyproject.toml     transcode-api        → module api
services/ui/pyproject.toml      transcode-ui         → module ui
services/splitter/pyproject.toml   transcode-splitter
services/worker/pyproject.toml     transcode-worker
services/finalizer/pyproject.toml  transcode-finalizer
```

Each member keeps its code in `src/<module>/`, as today. Import names don't change.

## Dependencies

Each member lists what its own code imports. Workspace members come from the repo, through `[tool.uv.sources] … = { workspace = true }`.

| Package | Depends on |
|---|---|
| `transcode-contracts` | nothing |
| `transcode-adapters` | `transcode-contracts`, `google-auth`, `google-cloud-storage>=2.18`, `google-cloud-firestore>=2.19`, `google-cloud-pubsub>=2.21` |
| `transcode-api` | `transcode-adapters`, `transcode-contracts`, `fastapi>=0.115`, `uvicorn>=0.30` |
| `transcode-ui` | `transcode-adapters`, `fastapi>=0.115`, `uvicorn>=0.30` |
| `transcode-splitter`, `-worker`, `-finalizer` | `transcode-adapters`, `transcode-contracts`, `fastapi>=0.115`, `uvicorn>=0.30` |
| root (`transcode`, virtual) | the five services; group `dev`: `pytest`, `httpx`, `static-ffmpeg` |

The `gcp` dependency group goes away: those packages are now `transcode-adapters` dependencies.

## Root `pyproject.toml`

```toml
[project]
name = "transcode"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["transcode-api", "transcode-ui", "transcode-splitter", "transcode-worker", "transcode-finalizer"]

[tool.uv]
package = false
required-version = ">=0.13.8,<0.14"   # same uv everywhere; Renovate bumps it (upgrades.md)

[tool.uv.workspace]
members = ["libs/*", "services/*"]

[tool.uv.sources]
transcode-api = { workspace = true }
transcode-ui = { workspace = true }
transcode-splitter = { workspace = true }
transcode-worker = { workspace = true }
transcode-finalizer = { workspace = true }

[dependency-groups]
dev = ["pytest>=8", "static-ffmpeg>=2.13", "httpx>=0.27"]

[tool.pytest.ini_options]
testpaths = ["evals"]
pythonpath = [".", "scripts"]
```

## Member `pyproject.toml` (example: `services/api`)

```toml
[project]
name = "transcode-api"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["transcode-adapters", "transcode-contracts", "fastapi>=0.115", "uvicorn>=0.30"]

[tool.uv.sources]
transcode-adapters = { workspace = true }
transcode-contracts = { workspace = true }

[tool.uv.build-backend]
module-name = "api"

[build-system]
requires = ["uv_build>=0.13,<0.14"]
build-backend = "uv_build"
```

## How it installs

| Where | Command | Your packages land as |
|---|---|---|
| laptop | `uv sync` | editable: a `.pth` file per member points at its `src/` |
| CI tests | `uv sync --locked` | editable; fails if `uv.lock` is stale |
| image | `uv sync --locked --no-dev --no-editable --package transcode-<service>` | copies in site-packages ([images.md](images.md)) |

## Changes outside the packages

- `pyproject.toml`: `pythonpath` keeps only `"."` and `"scripts"`.
- `scripts/` stays outside the packages. Scripts run with `uv run python scripts/…` and use the dev group.
- `README.md`: the quickstart is unchanged (`uv sync`, `uv run pytest`).
- `.gitignore`: add `dist/`.

## Evals (gate)

- `make test` passes.
- `uv lock --check` passes.
- `evals/test_packaging.py`: for each service, `uv run --package transcode-<service> --no-dev --exact python -c "import <module>.app"` succeeds. This catches a member that imports something it doesn't declare.

## Decisions

1. **Distribution names get a `transcode-` prefix; import names stay.** No code changes. Moving to a `transcode.*` namespace is a separate, later change.
2. **`uv_build` as the backend.** It needs no configuration beyond `module-name`, and its version follows uv's.
3. **Pin uv with `required-version`.** A different uv can write a different lockfile.
