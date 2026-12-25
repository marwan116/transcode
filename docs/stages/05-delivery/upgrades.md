# Pins and upgrades

Part of [Stage 5](../05-delivery.md). Phase P6.

## Goal

Every version that goes into a build is pinned in the repo. Nothing changes because time passed. Upgrades arrive as pull requests, which go through CI and the release pipeline like any other change.

## What is pinned

| What | Pinned in | Today |
|---|---|---|
| Python packages | `uv.lock` | pinned, but the image ignores it (fixed by [images.md](images.md)) |
| uv | `required-version` in `pyproject.toml`, the Dockerfile's `COPY --from`, `setup-uv` | not pinned |
| Python | `requires-python`, the base image | 3.12, from a floating tag |
| Base image | `FROM python:3.12-slim-bookworm@sha256:…` | floating tag `python:3.12-slim` |
| Debian packages (ffmpeg) | the base image digest | follow the base |
| Terraform providers | `infra/.terraform.lock.hcl` | gitignored |
| Terraform | `required_version` in `versions.tf`, `setup-terraform` | `>= 1.6` |
| CI actions | `uses: owner/action@<sha> # vX.Y` | no CI yet |

## Renovate

The Renovate GitHub app reads `renovate.json` and opens pull requests.

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["config:recommended", "helpers:pinGitHubActionDigests", "docker:pinDigests"],
  "schedule": ["before 6am on monday"],
  "timezone": "Etc/UTC",
  "lockFileMaintenance": { "enabled": true, "schedule": ["before 6am on monday"] },
  "vulnerabilityAlerts": { "schedule": ["at any time"], "labels": ["security"] },
  "packageRules": [
    { "matchPackageNames": ["google-cloud-*", "google-auth", "google-api-core"], "groupName": "google cloud clients" },
    { "matchPackageNames": ["fastapi", "starlette", "uvicorn"], "groupName": "web stack" },
    { "matchManagers": ["terraform"], "groupName": "terraform providers" },
    { "matchManagers": ["github-actions"], "groupName": "ci actions" },
    { "matchPackageNames": ["astral-sh/uv", "uv", "ghcr.io/astral-sh/uv"], "groupName": "uv" }
  ]
}
```

| Manager | Updates |
|---|---|
| `pep621` (uv) | `pyproject.toml` ranges and `uv.lock`; weekly `uv lock --upgrade` as lockfile maintenance |
| `dockerfile` | the base image digest and the uv image tag |
| `terraform` | provider versions and `.terraform.lock.hcl` hashes |
| `github-actions` | action SHAs |

Nothing merges on its own. Every Renovate PR needs green checks and a merge by a person, then rides the release pipeline through staging and the canary.

## By hand

```bash
uv tree --outdated --depth 1            # what has newer versions
uv lock --upgrade-package fastapi       # one package, minimal change to the rest
uv lock --upgrade                       # everything allowed by the ranges
terraform -chdir=infra init -upgrade    # providers, then commit .terraform.lock.hcl
```

## Larger upgrades

- **Python 3.12 → 3.13:** one PR that changes the base image, `requires-python` and `uv.lock`. Every image rebuilds; the release checks it like any other change.
- **uv minor version:** one PR that bumps all three uv pins together (the `uv` group above), plus the `uv_build` range in each member.
- **Provider major version:** one PR whose plan comment shows every resource the upgrade touches.

## Evals (gate)

- Renovate's first PR passes CI and reaches production through the pipeline.
- A security advisory against a locked package opens a PR on the same day.

## Decisions

1. **No automerge.** One person reviews every change in a small repo; a weekly batch keeps that cheap.
2. **Grouped PRs.** Packages released together (Google clients, the web stack) move together, so the lock never holds a half-upgraded set.
