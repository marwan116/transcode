# transcode

Async video transcoding service on Google Cloud, built spec-first. An ephemeral learning project: it scales to zero, and it gets torn down when it's not in use.

- Target architecture, what the stages build toward: [docs/stages/target/architecture.md](docs/stages/target/architecture.md)
- Eval plan and status: [docs/stages/target/evals.md](docs/stages/target/evals.md)
- Component specs: `services/*/SPEC.md`, shared contracts in `libs/contracts/SPEC.md`, shared I/O in `libs/adapters/SPEC.md`, infrastructure in `infra/SPEC.md`

## Layout

```
libs/contracts/       shared presets, message bodies, object keys
services/api/         job API: creates jobs, signs uploads, reports progress
services/splitter/    cut source into keyframe-aligned segments
services/worker/      transcode one segment to one rendition
services/finalizer/   concat segments into one MP4 per rendition
scripts/run_local.py  the same pipeline on one machine, no GCP
evals/                pytest evals for each layer
```

## Quickstart (local, no cloud)

```bash
uv sync
uv run pytest
uv run python scripts/run_local.py path/to/input.mp4 --work /tmp/transcode-run
```

Tests use static ffmpeg from the `static-ffmpeg` package, so no system install is needed.

## Workflow

1. Write the design first, in a stage doc under `docs/stages/`.
2. Add or update the eval that checks the change.
3. Implement until the eval passes. A component's `SPEC.md` describes only built code, and changes in the same commit as that code.
4. Publish the updated spec or visualization.
