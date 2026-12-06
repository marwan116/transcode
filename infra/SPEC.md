# Infrastructure

Terraform stack for the pipeline: an upload to the raw bucket starts the splitter through Eventarc, tasks reach the worker through Pub/Sub push, and the worker that completes a job starts the finalizer the same way. One stack, one file per component.

| File | Holds |
|---|---|
| `versions.tf` | provider (`google`, `time`) and Terraform versions |
| `variables.tf`, `outputs.tf` | inputs and outputs |
| `apis.tf` | APIs, the image local, Google service agents, the shared push identity |
| `storage.tf` | Artifact Registry, raw and work buckets |
| `splitter.tf` | splitter service, its identity, the Eventarc trigger, its IAM and the wait before it |
| `worker.tf` | worker service, tasks topic, its dead-letter topic and push subscription |
| `finalizer.tf` | finalizer service, finalize topic, its dead-letter topic and push subscription |
| `budget.tf` | optional budget alert |

## Resources

| Resource | Name | Purpose |
|---|---|---|
| APIs | cloudresourcemanager, run, pubsub, eventarc, artifactregistry, cloudbuild, storage, iam, billingbudgets | Enabled before the resources that use them. Not disabled on destroy. |
| Artifact Registry | `transcode` (Docker, `var.region`) | Holds the shared app image. |
| Bucket | `{project}-transcode-raw` | Uploads at `{job}/source.mp4`. Objects expire after 7 days. `force_destroy`. |
| Bucket | `{project}-transcode-work` | Segments, manifest, markers, outputs, final MP4s. Objects expire after 7 days. `force_destroy`. |
| Cloud Run | `transcode-splitter` | `APP=splitter`. 2 vCPU, 4 GiB, concurrency 1, 600 s, 0 to `max_splitter_instances`. |
| Cloud Run | `transcode-worker` | `APP=worker`. 2 vCPU, 2 GiB, concurrency 1, 600 s, 0 to `max_worker_instances`. |
| Cloud Run | `transcode-finalizer` | `APP=finalizer`. 2 vCPU, 2 GiB, concurrency 1, 600 s, 0 to `max_finalizer_instances`. |
| Eventarc trigger | `transcode-uploads` | `google.cloud.storage.object.v1.finalized` on the raw bucket → splitter `/upload`. In `var.region`, the bucket's location. |
| Wait | `time_sleep.eventarc_agent_ready` | 90 s after the Eventarc API is enabled, before the trigger is created. |
| Topic | `transcode-tasks` | `TranscodeTask`, published by the splitter. |
| Topic | `transcode-tasks-dlq` | Tasks that failed `max_delivery_attempts` times. |
| Subscription | `transcode-tasks-push` | → worker `/tasks`, OIDC, ack deadline 600 s. |
| Subscription | `transcode-tasks-dlq-hold` | Pull. Keeps dead-lettered tasks for 7 days; never expires. |
| Topic | `finalize-jobs` | `FinalizeJob`, published by the worker. |
| Topic | `finalize-jobs-dlq` | `FinalizeJob` messages that failed `max_delivery_attempts` times. |
| Subscription | `finalize-jobs-push` | → finalizer `/finalize`, OIDC, ack deadline 600 s. |
| Subscription | `finalize-jobs-dlq-hold` | Pull. Keeps dead-lettered `FinalizeJob` messages for 7 days; never expires. |
| Budget | `transcode-learning` | Only if `billing_account_id` is set. Alerts at 50%, 90%, 100% of `budget_amount_usd`. |

Each service's environment:

| Service | Env |
|---|---|
| splitter | `APP`, `RAW_BUCKET`, `WORK_BUCKET`, `TASKS_TOPIC` (full topic path) |
| worker | `APP`, `WORK_BUCKET`, `FINALIZE_TOPIC` (full topic path) |
| finalizer | `APP`, `WORK_BUCKET` |

## Identities and IAM

One service account per caller, each with the fewest roles that work.

| Principal | Role | On | Why |
|---|---|---|---|
| `transcode-splitter` | `storage.objectViewer` | raw bucket | Read uploads. |
| `transcode-splitter` | `storage.objectUser` | work bucket | Write segments, manifest, marker. |
| `transcode-splitter` | `pubsub.publisher` | `transcode-tasks` | Publish tasks. |
| `transcode-worker` | `storage.objectUser` | work bucket | Read segments, write outputs, list for fan-in. |
| `transcode-worker` | `pubsub.publisher` | `finalize-jobs` | Publish `FinalizeJob`. |
| `transcode-finalizer` | `storage.objectUser` | work bucket | Read outputs, write MP4s and `done.json`. |
| `transcode-push` | `run.invoker` | worker, finalizer | Pub/Sub's OIDC calls must pass the Cloud Run check. |
| `transcode-eventarc` | `run.invoker` | splitter | Eventarc's OIDC call must pass the Cloud Run check. |
| `transcode-eventarc` | `eventarc.eventReceiver` | project | Required for a trigger's service account. |
| Cloud Storage agent | `pubsub.publisher` | project | Cloud Storage events reach Eventarc through Pub/Sub. |
| Pub/Sub agent | `iam.serviceAccountTokenCreator` | `transcode-push` | Pub/Sub mints the OIDC token as that account. |
| Pub/Sub agent | `pubsub.publisher` | both DLQ topics | Forwards dead-lettered messages (`pubsub_forwards_to_*_dlq`). |
| Pub/Sub agent | `pubsub.subscriber` | both push subscriptions | Removes a message from the push subscription once forwarded (`pubsub_acks_dead_lettered_*`). Pushing itself needs no role. |

## Invariants

1. No service is public. Ingress is `ALL` so Pub/Sub and Eventarc can reach them, and the OIDC check is the only gate.
2. Infrastructure changes go through this stack only. No console edits, so `terraform plan` shows the real state.
3. Every resource name starts with `transcode-` or is a topic of the pipeline (`finalize-jobs*`); buckets use the project ID as a prefix.
4. Every `terraform apply` is preceded by a plan that the reader has checked.
5. Concurrency is 1 per instance for every service. One ffmpeg runs per instance.

## Image rollout

The registry must exist before the image can be pushed, so the first apply runs a placeholder image (`us-docker.pkg.dev/cloudrun/container/hello`, chosen when `image` is empty). `make deploy` builds the shared image, then applies with `image` set. All three services run the same image; `APP` picks the app.

| Apply | `image` | Result |
|---|---|---|
| `make infra-apply` | empty | Buckets, topics, trigger exist. Services run the placeholder. |
| `make deploy` | `…/transcode/app:<sha>` | Services run the real apps. |

`make infra-apply` without `image` points the services back at the placeholder. Change the image through `make deploy`.

## Inputs

| Variable | Default | Notes |
|---|---|---|
| `project_id` | none | Required. |
| `region` | `us-central1` | Cloud Run, registry, buckets, trigger. |
| `image` | `""` | Empty uses the placeholder. |
| `max_worker_instances` | 5 | Caps spend and parallel transcodes. |
| `max_splitter_instances` | 2 | One upload per instance. |
| `max_finalizer_instances` | 2 | One job per instance. |
| `max_delivery_attempts` | 5 | Before a DLQ, for both push subscriptions. |
| `billing_account_id` | `""` | Empty skips the budget. |
| `budget_amount_usd` | 20 | Monthly budget. |

Set these in `terraform.tfvars`, which is gitignored. `terraform.tfvars.example` is the template.

## Outputs

| Output | Used by |
|---|---|
| `raw_bucket` | `make upload`, cloud eval. |
| `work_bucket` | Cloud evals. |
| `image_repository` | Reference for the image path. |
| `service_urls` | Reference: the base URL of each service. |
| `dead_letter_subscriptions` | Where to look when a job stalls: `gcloud pubsub subscriptions pull NAME --limit 10`. |

## Evals

| Check | How | Gate |
|---|---|---|
| Formatting | `terraform fmt -check -recursive infra` | Local, every change. |
| Configuration | `terraform -chdir=infra validate` | Local, every change. |
| Plan is as expected | Read `make infra-plan` output before apply | Manual, every apply. |
| Deployed stack works | `make verify JOB=…` (cloud evals) | Stage gate. |

## Failure modes

| Symptom | Likely cause | Check |
|---|---|---|
| `403` on a plan or apply | API not yet enabled or still propagating, or a missing role | `gcloud services list --enabled`; retry after a few minutes |
| Trigger creation fails: "Permission denied while using the Eventarc Service Agent" | Eventarc API just enabled, and its service agent's permissions took longer than the 90 s wait to propagate | Wait a few minutes, then plan and apply again (only the trigger is left) |
| Trigger creation fails on publishing | Cloud Storage agent can't publish yet (IAM propagation) | Retry the apply |
| Upload, but no segments | Trigger not firing, or splitter rejects the call | Splitter logs; `gcloud eventarc triggers describe transcode-uploads --location REGION` |
| Pushes return `403` | OIDC audience mismatch or invoker missing | Subscription `oidc_token.audience` equals the service URI |
| Outputs complete, no final MP4s | `FinalizeJob` not published or not delivered | Worker logs for "published FinalizeJob"; pull `finalize-jobs-dlq-hold` |
| Messages in a `*-dlq-hold` subscription | The service returned non-2xx on every attempt | That service's Cloud Run logs |

## Cost

Idle: near zero. Every service scales to zero, and both buckets expire objects after 7 days. A test run is a few minutes of 2-vCPU instances. The budget alert covers mistakes.

## Decisions

1. **Push subscriptions over pull.** Cloud Run scales on requests, so push drives scale-out.
2. **One stack that grows, one file per component.** One plan and one teardown. Each stage adds files or resources.
3. **Local state, gitignored.** Fine for a throwaway project. Remote state comes with the first shared environment.
4. **Placeholder image on the first apply.** Avoids a chicken-and-egg with the registry.
5. **Force-destroy buckets.** Teardown must not stall on test data.
6. **Image tag is the git short SHA of `HEAD`.** `make image` builds the working tree, so commit before `make deploy`. Otherwise the tag names a commit that doesn't match the image.
7. **One image, `APP` picks the service.** One build per deploy, and every service runs the same ffmpeg. An env var rather than a container command, so the placeholder image still starts on the first apply.
8. **Raw uploads in their own bucket.** Eventarc filters Cloud Storage events by bucket only. A shared bucket would trigger the splitter on its own writes.
9. **`objectUser` on the work bucket, not `objectAdmin`.** The services get, list and create objects, and an upload over an existing key also needs delete. `objectUser` covers all four. `objectAdmin` adds object IAM and retention overrides, which nothing uses; uniform bucket-level access rules out object IAM anyway. `objectCreator` plus `objectViewer` is too little: a redelivered task's re-upload would fail without delete.
10. **A pull subscription on each dead-letter topic.** A topic keeps no messages, so without one, dead-lettered messages would be dropped.
11. **Wait 90 s before creating the trigger.** Enabling the Eventarc API returns before its service agent can act, so a trigger created right away fails. A fixed wait keeps a fresh apply to one run. It costs 90 s on every fresh apply, overlapped with creating the other resources. Moving APIs into a separate bootstrap stack would remove the race, at the cost of a second stack.
