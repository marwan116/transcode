# Pull request checks

Part of [Stage 5](../05-delivery.md). Phase P4. Needs [packaging.md](packaging.md), [images.md](images.md) and [environments.md](environments.md).

## Goal

Every pull request proves, before merge, that the lockfile is current, the evals pass, the affected images build and pass their checks, and the Terraform plan is visible to the reviewer.

## Workflow: `.github/workflows/ci.yml`

Runs on every push to a pull request. A newer push cancels the older run (`concurrency: ci-${{ github.ref }}`).

```
lock ──► test ──► packaging
  │
  ├──► affected ──► image (one job per affected service: build locally, run image evals)
  │
  └──► terraform: fmt -check · validate · plan staging · plan production → PR comment
                                                   ▼
                                     required checks ──► merge allowed
```

| Job | Runs | Needs GCP? |
|---|---|---|
| `lock` | `uv lock --check` | no |
| `test` | `uv sync --locked`, `uv run pytest`, `node --test 'evals/ui/*.test.mjs'` | no |
| `packaging` | `uv run pytest evals/test_packaging.py` | no |
| `affected` | `uv run python scripts/affected.py $BASE $HEAD` → job matrix | no |
| `image` | `docker build --target <base>-final --build-arg PACKAGE=<s>`, then `pytest -m image` against it; nothing is pushed | no |
| `terraform` | `fmt -check -recursive`, `validate`, `plan` for staging and production; one PR comment lists the resources that change, and the job log has the full plans | yes, as `tf-plan` (read-only) |

Cloud evals don't run on PRs; they run on staging after merge ([cd.md](cd.md)).

## Setup

- `astral-sh/setup-uv` with `version: "0.13.8"` and its cache on.
- `hashicorp/setup-terraform` with the version from `versions.tf`.
- Every action pinned by commit SHA, with the version in a comment ([upgrades.md](upgrades.md)).
- Default `permissions: contents: read`. The `terraform` job adds `id-token: write` (to sign in) and `pull-requests: write` (to comment).

## Identities

CI signs in to Google Cloud through Workload Identity Federation. GitHub issues a short-lived token per job, and Google trades it for a service account's token. There are no key files.

```
GitHub job ──OIDC token──► WIF pool "github" (ops) ──impersonate──► service account
                           provider condition:
                           assertion.repository == "<owner>/transcode"
```

| Service account | Roles | Who may impersonate |
|---|---|---|
| `tf-plan` | Viewer and Security Reviewer on staging and production; read on the state bucket | any ref of the repo |
| `ci-builder` | Cloud Build editor and Artifact Registry writer in `ops` | `refs/heads/main` |
| `deployer` | Cloud Run developer in staging and production; act as each runtime service account | `refs/heads/main` |
| `tf-staging` | Owner of staging; write on its state prefix | `refs/heads/main` |
| `tf-production` | Owner of production; write on its state prefix | `refs/heads/main` and GitHub environment `production` |

The conditions sit on each service account's `roles/iam.workloadIdentityUser` binding (`principalSet://…/attribute.ref/refs/heads/main`), so a branch can never apply or deploy.

## Branch protection on `main`

- Require the checks `lock`, `test`, `packaging`, `image`, `terraform`.
- Require the branch to be up to date before merge.
- No direct pushes, including by admins.
- Approving review: see decision 7 in the [stage doc](../05-delivery.md#decisions-to-confirm).

## Evals (gate)

- A PR that edits a `pyproject.toml` without `uv lock` fails `lock`.
- A PR that touches only `services/ui` builds only the `ui` image.
- A PR that changes `infra/` shows a plan comment for both envs.
- A clean PR passes every required check.

## Decisions

1. **PR images are built but not pushed.** PR jobs need no write access anywhere, and the image evals run on the runner.
2. **Plan on PRs, apply only after merge.** The reviewer sees the infra change next to the code, and only `main` can change an environment.
