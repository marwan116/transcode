# Stage 1: MVP (worker on Cloud Run, fed by Pub/Sub)

Status: done (gate passed 2026-12-05). This page records Stage 1 as it was built. Stage 2 moved the stack from `infra/mvp/` to `infra/`, replaced `scripts/mvp_publish.py` and `make publish` with the splitter service and `make upload`, and replaced the worker image with a shared one. The current runbook is in [02-pipeline.md](02-pipeline.md).

## Goal

Prove the core loop on Google Cloud: a task published to Pub/Sub reaches a Cloud Run worker, which writes a correct segment to Cloud Storage. No splitter, API, gateway, UI, or Firestore yet. A script plays the splitter's role.

## In scope

- Terraform stack in `infra/mvp/`: APIs, Artifact Registry, work bucket, two topics (tasks and dead-letter), a push subscription with OIDC, the worker Cloud Run service, IAM, and an optional budget alert.
- Worker HTTP app (`services/worker/src/worker/app.py`): accepts Pub/Sub pushes at `POST /tasks`.
- Worker image (`services/worker/Dockerfile`), built in Cloud Build (`cloudbuild.yaml`).
- `scripts/mvp_publish.py`: makes a test video, cuts it, uploads the segments, and publishes the tasks.
- Makefile runbook. Each step is one target.

## Out of scope

Splitter, finalizer, API, Firestore, gateway, UI, and per-user limits. The worker has no Firestore writes, so duplicate deliveries re-run the task and overwrite the same output key. That is safe for now.

## Interfaces

| Path | Input | Output |
|---|---|---|
| `POST /tasks` | Pub/Sub push envelope with a `TranscodeTask` | `204` on success; `200` for bad input or a missing segment (acked, not retried); `500` if ffmpeg fails (retried, then dead-lettered) |
| Pub/Sub `transcode-tasks` | `TranscodeTask` JSON | pushed to the worker |
| GCS `work/{job}/segments/` | source segments (written by the publish script) | read by the worker |
| GCS `work/{job}/{rendition}/` | transcoded segments | written by the worker |

## Resource inventory

Spec: [infra/mvp/SPEC.md](../../infra/mvp/SPEC.md). Resources are in `infra/mvp/main.tf`. Visual page: `docs/visuals/out/stage1.html`.

## Decisions

1. **Push, not pull.** Cloud Run autoscales on requests, so the push subscription drives scale-out.
2. **Concurrency 1 per instance.** One ffmpeg per instance, so latency is predictable.
3. **Acknowledge bad input.** A malformed body or missing segment returns 2xx. Retrying can't fix either, and a retry loop would waste compute.
4. **State stays local.** Terraform state is gitignored. Fine for a throwaway project.
5. **Placeholder image on the first apply.** The registry has to exist before the image can be pushed, so the first apply uses a stock image, and the second apply points at the real one.

## Runbook

Run from the repo root. You need a GCP project with billing linked, and `gcloud auth login` and `gcloud auth application-default login` already done.

```bash
export PROJECT=your-project-id
gcloud config set project $PROJECT
gcloud services enable cloudresourcemanager.googleapis.com         # bootstrap, once per project: Terraform needs it to read the project
cp infra/mvp/terraform.tfvars.example infra/mvp/terraform.tfvars   # set project_id

make test          # 1. local evals must pass before any cloud spend
make infra-init    # 2. download providers
make infra-plan    # 3. read the plan: nothing unexpected
make infra-apply   # 4. create the registry, bucket, topics, and service (placeholder image)
make deploy        # 5. build the worker image in Cloud Build, then point the service at it
make publish       # 6. publish a test job; note the job ID it prints
make verify JOB=j-1234567890   # 7. the cloud eval (replace with your job ID)
make teardown      # 8. when done: destroy everything
```

## Evals (gate)

| Eval | File | Runs | Status |
|---|---|---|---|
| Worker: valid task writes the right segment | `evals/test_worker_app.py` | locally | passing |
| Worker: malformed body and unknown rendition are acked | `evals/test_worker_app.py` | locally | passing |
| Worker: missing segment is acked | `evals/test_worker_app.py` | locally | passing |
| Worker: ffmpeg failure returns 500 | `evals/test_worker_app.py` | locally | passing |
| Cloud: every rendition segment of a published job matches its preset | `evals/test_mvp_cloud.py` | `make verify` on a deployed stack | passing (2026-12-05, job `j-1796524480`) |
| Terraform: formatting and configuration valid | `terraform fmt -check`, `terraform validate` | locally | passing |

The gate is met when the local evals pass and `make verify` passes on a deployed stack.

## Cost

Idle cost is near zero: Cloud Run scales to zero, and the bucket holds a few MB that expire after 7 days. A test run is a few minutes of 2-vCPU instances. Set `billing_account_id` to get budget alerts at 50%, 90%, and 100% of `budget_amount_usd`.

## Risks

- **Pub/Sub permissions.** The Pub/Sub service agent needs roles to push with OIDC and to forward to the dead-letter topic. These are in `main.tf`, with comments.
- **Timeouts.** A task must finish inside the 600 s push deadline. The worker's ffmpeg timeout is 480 s.
- **Cloud Build permissions.** Newer projects may need extra roles for the Cloud Build service account to push to Artifact Registry. If `make image` fails with a permission error, grant `roles/artifactregistry.writer` to it.
