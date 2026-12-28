# Stage 5: Delivery (packaging, images, environments, CI/CD)

Status: in progress.

| Phase | State |
|---|---|
| P1 packaging | done: `make test` and `evals/test_packaging.py` pass |
| P2 images | done: five images built in Cloud Build and passed `image_probe.py`; `dev` runs them by digest; the Stage 1–4 cloud evals pass on `dev` |
| P7 compatibility | done: readers ignore unknown fields; `evals/test_contract_compat.py` fails without that fix |
| P3 environments | written, not applied: needs `infra/bootstrap/` applied and `dev`'s state migrated |
| P4 PR checks, P5 release | written, not run: need the GitHub repo, its variables and environments, and P3 |
| P6 upgrades | written: needs the Renovate app installed on the repo |

### As built, where it differs from the specs

- **No `.tfbackend` files, and no IDs in `env/*.tfvars`.** The bucket and prefix are passed by `make infra-init` and the workflows. Project IDs come from `local.mk` (gitignored) or GitHub variables, and the billing account from a GitHub secret.
- **Bootstrap also creates the three projects,** a build-source bucket, and `transcode-cloud-build`, the account Cloud Build runs as.
- **Terraform hands the image and traffic to the pipeline from P2,** not P3. `make deploy` already uses `gcloud run deploy`, so the image moved out of Terraform with the per-service images.
- **`tf-production` is bound to the GitHub environment `production`,** whose deployment rule allows `main` only. One binding can't require both a branch and an environment.
- **Branch protection requires one check, `ci-ok`.** It passes when every other job passed or was skipped, so a PR with no affected images still merges.
- **`release.json` is `{registry, images: {service: digest}}`.** `scripts/rollout.py` runs the deploy and canary steps, calling `scripts/verify_rollout.py` at each one.
- **A canary with too little traffic passes after three windows, with a warning.** On a quiet service, no traffic is no evidence of harm. Dead letters still fail it at any traffic level.

## Goal

A change reaches production only through a reviewed pull request and a pipeline. The pipeline builds each affected service once and deploys that exact image to staging, then to production in traffic steps. Rolling back moves traffic and needs no rebuild. Every version in the build is pinned, and a bot proposes upgrades as pull requests.

## What changes

```
Stage 4                                         Stage 5
-------                                         -------
one root pyproject, code found via PYTHONPATH   uv workspace: 7 packages, one uv.lock          CHANGED
image installs deps with pip, ignores uv.lock   image installs exactly uv.lock, ships .venv    CHANGED
one image for five services                     one image per service (web or media base)      CHANGED
one project, applied from a laptop              dev (laptop) · staging · production (pipeline)  NEW
local Terraform state                           state in GCS, provider lock committed          CHANGED
Terraform sets the image                        Terraform owns the service; the pipeline owns
                                                the image and the traffic split                CHANGED
make deploy: 100% at once                       canary 10% → 50% → 100%, checked at each step   NEW
no CI                                           checks on every PR; build and deploy on main   NEW
versions drift silently                         everything pinned; Renovate opens bump PRs     NEW
```

The services' code doesn't change, apart from the contract compatibility rule in [cd.md](05-delivery/cd.md#contract-compatibility).

## Specs

| Workstream | Spec |
|---|---|
| uv workspace packaging | [05-delivery/packaging.md](05-delivery/packaging.md) |
| Images and builds | [05-delivery/images.md](05-delivery/images.md) |
| Environments and Terraform | [05-delivery/environments.md](05-delivery/environments.md) |
| Pull request checks | [05-delivery/ci.md](05-delivery/ci.md) |
| Release and rollout | [05-delivery/cd.md](05-delivery/cd.md) |
| Pins and upgrades | [05-delivery/upgrades.md](05-delivery/upgrades.md) |

## In scope

- A uv workspace, with each lib and service as its own package.
- A two-stage Dockerfile that installs from `uv.lock` and builds one image per service.
- Three environments: `dev` (today's flow, from a laptop), `staging` and `production` (pipeline only).
- An `ops` project holding the image registry, Terraform state and CI identities.
- GitHub Actions for pull request checks and for release, with Workload Identity Federation and no keys.
- Canary rollout with automatic rollback, and a contract compatibility eval.
- Renovate for Python packages, base images, uv, Terraform providers and CI actions.

## Out of scope (later)

Multi-region, a custom domain, Cloud Armor, SLO dashboards and paging, and load tests. Load tests and failure injection stay in the next stage, which can now run against staging.

## Phases

One pull request per phase. Each phase leaves the system working and passes its own gate before the next starts.

```
P1 packaging ──► P2 images ──► P3 environments ──► P4 PR checks ──► P5 release ──► P6 upgrades
                                                              └─────► P7 contract compatibility (any time after P1)
```

| Phase | Delivers | Gate |
|---|---|---|
| P1 packaging | workspace, 8 `pyproject.toml` files, regenerated `uv.lock`, shorter pytest path | `make test` passes; each service imports with only its own package installed |
| P2 images | new Dockerfile, per-service images, `scripts/affected.py`; `make deploy` on `dev` uses them | image evals pass; `make verify` passes on `dev` |
| P3 environments | `infra/bootstrap/` (ops project), GCS state, committed provider lock, env files, Terraform hands image and traffic to the pipeline | `terraform plan` is clean for `dev`, `staging` and `production` |
| P4 PR checks | `.github/workflows/ci.yml`, branch protection | a PR with a stale lock fails; a clean PR passes every check |
| P5 release | `.github/workflows/release.yml`, `scripts/verify_rollout.py` | a merge reaches production through staging; a broken revision is rolled back on its own |
| P6 upgrades | `renovate.json`, pinned base image and actions | Renovate's first PR passes CI and ships through the pipeline |
| P7 compatibility | message fixtures and `evals/test_contract_compat.py` | the eval fails on a breaking change to a message |

## Evals (gate)

Written first, failing, before the code.

| Eval | File | Runs |
|---|---|---|
| Each service imports in an environment holding only its own package and its dependencies | `evals/test_packaging.py` | locally, CI |
| `uv.lock` matches every `pyproject.toml` | `uv lock --check` | CI |
| Changed paths map to the right services: a UI file → `ui`; `libs/adapters` → all five; `libs/contracts` → all but `ui`; `uv.lock` or the Dockerfile → all five | `evals/test_affected.py` | locally, CI |
| Each image: code loads from site-packages; no `/app/libs`, `/app/services` or `uv`; ffmpeg only in media images; runs as uid 1000 | `evals/test_image.py` (marker `image`) | CI, after build |
| Current code reads every committed message fixture of the previous release | `evals/test_contract_compat.py` | locally, CI |
| Production runs the same digest as staging for each service | `scripts/verify_rollout.py --check-digests` | release |
| A revision that fails its checks at 10% is rolled back to 0% without a rebuild | rollback drill on staging | gate, by hand |
| The Stage 1–4 cloud evals pass on staging | `pytest -m cloud` | release, every merge |

## Runbook

```bash
# day to day
git switch -c my-change && … && gh pr create   # 1. PR checks run (ci.yml)
                                               # 2. merge: release.yml builds affected services,
                                               #    deploys to staging, runs the cloud evals
                                               # 3. approve the production environment in GitHub;
                                               #    the canary steps run and check themselves

# your own sandbox, as before
make test && make infra-apply ENV=dev && make deploy ENV=dev && make upload && make verify JOB=… OWNER=…

# emergency rollback (seconds, no rebuild)
gcloud run services update-traffic transcode-worker --to-revisions PREVIOUS_REVISION=100 \
  --region us-central1 --project PROD_PROJECT
```

## Cost

Staging and production scale to zero like `dev`. The new fixed costs are small: image storage in Artifact Registry (old images are cleaned up), the Terraform state bucket, and GitHub Actions minutes. Container scanning is billed per image, so it is a decision below.

## Risks

- **Terraform and the pipeline both touch the services.** Terraform ignores the image and the traffic split, and the pipeline changes only those. A plan that shows either changing is a bug ([environments.md](05-delivery/environments.md#who-owns-what)).
- **Canary on push-driven services.** Pub/Sub and Eventarc push to the service URL, so the traffic split should apply to them. The rollback drill checks this on staging before production relies on it.
- **Mixed versions during a rollout.** Old and new revisions read the same topics. The compatibility eval and the deploy order (consumers first) keep that safe.
- **Bootstrap is the one manual step.** The `ops` project, its state bucket and the CI identities are created once, by a person, from `infra/bootstrap/`.
- **No remote yet.** The repository has no GitHub remote. P4 needs one.

## Decisions to confirm

1. **Delivery becomes Stage 5, and Scale moves to Stage 6.** Load tests are more useful against a staging environment that the pipeline keeps current.
2. **GitHub Actions for CI and release.** It needs the repo on GitHub. Cloud Build triggers are the alternative, with the same GitHub connection.
3. **Rollout with `gcloud run` steps, not Cloud Deploy.** Cloud Deploy applies a whole service manifest, which would fight Terraform over the service's settings. `gcloud run deploy --image` changes only the image ([cd.md](05-delivery/cd.md#why-not-cloud-deploy)).
4. **One image per service, on two bases.** `web` (Python only) for `api` and `ui`; `media` (Python and ffmpeg) for the rest.
5. **Three environments plus `ops`.** `dev` keeps today's laptop flow for learning; `staging` and `production` are pipeline-only.
6. **Container scanning on or off.** It finds known CVEs in each pushed image, at a per-image price.
7. **Review rule.** For a one-person repo, require passing checks but not an approving review.
