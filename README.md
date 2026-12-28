# transcode

Async video transcoding service on Google Cloud, built spec-first. An ephemeral learning project: it scales to zero, and it gets torn down when it's not in use.

- Target architecture, what the stages build toward: [docs/stages/target/architecture.md](docs/stages/target/architecture.md)
- Eval plan and status: [docs/stages/target/evals.md](docs/stages/target/evals.md)
- Component specs: `services/*/SPEC.md`, shared contracts in `libs/contracts/SPEC.md`, shared I/O in `libs/adapters/SPEC.md`, infrastructure in `infra/SPEC.md`

## Layout

```
libs/contracts/       shared presets, message bodies, object keys
libs/adapters/        Cloud Storage, Firestore and Pub/Sub behind small interfaces
services/api/         job API: creates jobs, signs uploads, reports progress
services/ui/          the web page
services/splitter/    cut source into keyframe-aligned segments
services/worker/      transcode one segment to one rendition
services/finalizer/   concat segments into one MP4 per rendition
scripts/run_local.py  the same pipeline on one machine, no GCP
evals/                pytest evals for each layer
infra/                the service stack, one Terraform root for dev, staging and production
infra/bootstrap/      the ops project: registry, state, CI identities
.github/workflows/    PR checks (ci.yml) and release (release.yml)
```

Each lib and service is a package in one uv workspace with one `uv.lock`, and each service ships as its own image ([Stage 5](docs/stages/05-delivery.md)).

## Quickstart (local, no cloud)

```bash
uv sync
uv run pytest
uv run python scripts/run_local.py path/to/input.mp4 --work /tmp/transcode-run
```

Tests use static ffmpeg from the `static-ffmpeg` package, so no system install is needed.

## Shipping a change

Open a pull request. `ci.yml` checks the lock, the evals, the affected images and the Terraform plan. A merge to `main` runs `release.yml`. It builds the affected services once and deploys them to staging, where the cloud evals run. After approval it rolls them into production in canary steps. The `make` targets drive your own `dev` project from a laptop.

## Workflow

1. Write the design first, in a stage doc under `docs/stages/`.
2. Add or update the eval that checks the change.
3. Implement until the eval passes. A component's `SPEC.md` describes only built code, and changes in the same commit as that code.
4. Publish the updated spec or visualization.
