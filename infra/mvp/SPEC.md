# Infrastructure: stage 1 (MVP)

Terraform stack for the stage 1 loop: task published to Pub/Sub, pushed to a Cloud Run worker, segment written to Cloud Storage. Config lives in `main.tf`, `variables.tf` and `outputs.tf`. Stage scope is in [docs/stages/01-mvp.md](../../docs/stages/01-mvp.md).

## Scope

In: APIs, Artifact Registry, work bucket, tasks and dead-letter topics, push subscription (OIDC), worker service, service accounts and IAM, optional budget alert.

Out: everything else. The splitter and finalizer run only in the local runner.

## Resources

| Resource | Name | Purpose |
|---|---|---|
| APIs (`google_project_service`) | cloudresourcemanager, run, pubsub, artifactregistry, cloudbuild, storage, iam, billingbudgets | Must be enabled before the resources that use them. Not disabled on destroy. |
| Artifact Registry | `transcode` (Docker, `var.region`) | Holds the worker image. |
| Bucket | `{project}-transcode-work` | Segments and outputs. Uniform access. Objects expire after 7 days. `force_destroy` so teardown works with data present. |
| Service account | `transcode-worker` | Runs the worker. Can read and write objects in the work bucket. |
| Service account | `transcode-push` | Signs the OIDC token Pub/Sub sends. Can invoke the worker. |
| Topic | `transcode-tasks` | Tasks published by the splitter's stand-in (`scripts/mvp_publish.py`). |
| Topic | `transcode-tasks-dlq` | Tasks that failed `max_delivery_attempts` times. |
| Subscription | `transcode-tasks-push` | Pushes to `{worker_url}/tasks` with an OIDC token. Ack deadline 600 s. |
| Cloud Run service | `transcode-worker` | 2 vCPU, 2 GiB, concurrency 1, 600 s timeout, 0 to `max_worker_instances`. Not public: only `transcode-push` may invoke it. |
| Budget | `transcode-learning` | Created only if `billing_account_id` is set. Alerts at 50%, 90%, 100% of `budget_amount_usd`. |

## Identities and IAM

Each grant is the smallest that works. Pub/Sub's own service agent (`service-{number}@gcp-sa-pubsub.iam.gserviceaccount.com`) needs three of them.

| Principal | Role | On | Why |
|---|---|---|---|
| `transcode-worker` | `storage.objectAdmin` | work bucket | Read source segments, write outputs. |
| `transcode-push` | `run.invoker` | worker service | Pub/Sub's OIDC call must pass the Cloud Run check. |
| Pub/Sub agent | `iam.serviceAccountTokenCreator` | `transcode-push` | Pub/Sub mints the OIDC token as that account. |
| Pub/Sub agent | `pubsub.publisher` | DLQ topic | Forwards dead-lettered messages. |
| Pub/Sub agent | `pubsub.subscriber` | push subscription | Acks forwarded messages. |

## Invariants

1. The worker is never public. Ingress is `ALL` so Pub/Sub can reach it, and the OIDC check is the only gate.
2. Infrastructure changes go through this stack only. No console edits, so `terraform plan` shows the real state.
3. Every resource name starts with `transcode-` (except the bucket, which uses the project ID as a prefix). Teardown can find them by name.
4. Every `terraform apply` is preceded by a plan that the reader has checked.
5. Concurrency is 1 per instance. One ffmpeg runs per instance, so the timeout in the worker spec applies to each task.

## Image rollout

The registry must exist before the image can be pushed, so the first apply uses a placeholder image (`us-docker.pkg.dev/cloudrun/container/hello`, chosen when `worker_image` is empty). After `make image`, the second apply sets `worker_image` to the built tag.

| Apply | `worker_image` | Result |
|---|---|---|
| 1 | empty | Registry and bucket exist. Worker runs the placeholder. |
| 2 | `…/transcode/worker:<sha>` | Worker runs the real image. |

## Inputs

| Variable | Default | Notes |
|---|---|---|
| `project_id` | none | Required. |
| `region` | `us-central1` | Cloud Run, registry and bucket. |
| `worker_image` | `""` | Empty uses the placeholder. |
| `max_worker_instances` | 5 | Caps spend and parallel transcodes. |
| `max_delivery_attempts` | 5 | Before the DLQ. |
| `billing_account_id` | `""` | Empty skips the budget. |
| `budget_amount_usd` | 20 | Monthly budget. |

Set these in `terraform.tfvars`, which is gitignored. `terraform.tfvars.example` is the template.

## Outputs

| Output | Used by |
|---|---|
| `worker_url` | Reference for the push endpoint. |
| `tasks_topic` | `scripts/mvp_publish.py --topic`. |
| `work_bucket` | `scripts/mvp_publish.py --bucket`, cloud eval. |
| `image_repository` | `make image` tag prefix. |
| `dead_letter_topic` | Where to look when a job stalls. |

## Evals

| Check | How | Gate |
|---|---|---|
| Formatting | `terraform fmt -check -recursive infra/mvp` | Local, every change. |
| Configuration | `terraform -chdir=infra/mvp validate` | Local, every change. |
| Plan is as expected | Read `make infra-plan` output before apply | Manual, every apply. |
| Deployed stack works | `make verify JOB=…` (cloud eval) | Stage 1 gate. |

Terraform has no unit tests here. The cloud eval checks the result, which is what matters.

## Failure modes

| Symptom | Likely cause | Check |
|---|---|---|
| `403` on a plan or apply | API not yet enabled, or missing role | `gcloud services list --enabled` |
| Apply fails on the budget | Billing account not linked or not open | `gcloud billing projects describe` |
| Pushes never arrive | Pub/Sub agent missing a role | IAM bindings above |
| Pushes return `403` | OIDC audience mismatch or invoker missing | Subscription `oidc_token.audience` equals the service URI |
| Messages pile in the DLQ | Worker `500` on every attempt | Cloud Run logs for `transcode-worker` |

## Cost

Idle: near zero. Cloud Run scales to zero, and the bucket keeps a few MB for 7 days. A test run is a few minutes of 2-vCPU instances. The budget alert covers mistakes.

## Decisions

1. **Push subscription over pull.** Cloud Run scales on requests, so push drives scale-out.
2. **One Terraform stack per stage.** Each stage's stack is reviewed and applied on its own, so a plan stays small.
3. **Local state, gitignored.** Fine for a throwaway project. Remote state comes with the first shared environment.
4. **Placeholder image on the first apply.** Avoids a chicken-and-egg with the registry.
5. **Force-destroy bucket.** Teardown must not stall on test outputs.
6. **Image tag is the git short SHA of `HEAD`.** `Makefile` sets `TAG` from `git rev-parse --short HEAD`. `make image` builds the working tree, so commit before `make deploy`. Otherwise the tag names a commit that doesn't match the image.
