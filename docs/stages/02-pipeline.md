# Stage 2: Pipeline (upload in, one MP4 per rendition out)

Status: done (gate passed 2026-12-06, on the Stage 3 deployment). Stage 2's cloud eval was not run on its own; it passed on job `j-09f2aaad68ecedb9`, which ran through the Stage 3 stack. This page records Stage 2 as it was built. The current runbook is in [03-jobs.md](03-jobs.md).

## Goal

Uploading a file to the raw bucket produces one MP4 per rendition, with no script in the loop. The splitter runs on an Eventarc event, and the worker that finishes the last task starts the finalizer.

## What changes

```
Stage 1                                      Stage 2
-------                                      -------
make publish (script splits + publishes)     make upload → GCS raw/{job}/source.mp4
        │                                            │ Eventarc: object finalized
        ▼                                            ▼
                                             [Splitter]  split, manifest, publish      NEW
Pub/Sub transcode-tasks ──push──►            Pub/Sub transcode-tasks ──push──►
[Worker]  writes {job}/{r}/{i}.ts            [Worker]  writes {job}/{r}/{i}.ts
                                                     │ last output? → FinalizeJob      NEW
                                                     ▼
                                             Pub/Sub finalize-jobs ──push──►           NEW
                                             [Finalizer]  concat → {job}/final/{r}.mp4 NEW
                                                          writes {job}/final/done.json
```

## In scope

- Splitter service: Eventarc → `POST /upload`.
- Worker: fan-in after each output.
- Finalizer service: `finalize-jobs` push → `POST /finalize`.
- Raw bucket, `finalize-jobs` topic and its dead-letter topic, Eventarc trigger, IAM.
- One image for all three services (root `Dockerfile`).
- Terraform moves from `infra/mvp/` to `infra/`, one file per component.
- `make upload` (`scripts/upload.py`) replaces `make publish` and `scripts/mvp_publish.py`; `make verify` runs both cloud evals.

## Out of scope

Firestore, job status, progress, the API, gateway and UI, a separate outputs bucket, signed URLs, the 60-minute source cap. Final MP4s stay in the work bucket under `{job}/final/`, which the 7-day lifecycle rule already covers.

## Job state without a database

Stage 2 has no Firestore. Each job's progress is in object names in the work bucket. Cloud Storage lists are strongly consistent, so a worker sees every upload that finished before its list call.

| Object | Written by | Means |
|---|---|---|
| `{job}/segments/{i}.ts` | splitter | source segment |
| `{job}/manifest.json` | splitter, before publishing | `{"segments": N, "renditions": ["1080p", "720p", "480p"]}` |
| `{job}/tasks.published` | splitter, after every publish returned | the split is complete; a repeated event skips |
| `{job}/{r}/{i}.ts` | worker | transcoded segment |
| `{job}/final/{r}.mp4` | finalizer | joined output |
| `{job}/final/done.json` | finalizer, last | the job is finished; repeated `FinalizeJob` skips |

## Behaviour

### Splitter (`POST /upload`)

1. Read the Cloud Storage event. The object must be named `{job}/source.mp4`; anything else returns `200` and is ignored. Eventarc filters by bucket only, not by path.
2. If `{job}/tasks.published` exists, return `200` (duplicate event).
3. Download the source and split it with `split_source`. If ffmpeg fails, the file isn't a usable video: log it and return `200`.
4. Upload the segments, then write the manifest.
5. Publish one `TranscodeTask` per (rendition, segment) and wait for every publish to return.
6. Write `tasks.published` and return `204`.

A crash at any step returns no `2xx`, so Eventarc redelivers and the splitter starts again. Segments and the manifest are overwritten with the same content. A crash after step 5 publishes the tasks twice, which is safe: the worker's output keys are fixed.

### Worker fan-in (after its upload)

1. Read the manifest. Count the objects under `{job}/{r}/` for each rendition.
2. If the count is below `segments × renditions`, return `204`.
3. If `{job}/final/done.json` exists, return `204`.
4. Publish `FinalizeJob` and return `204`. If the publish fails, return `500`, so Pub/Sub redelivers the task and step 1 runs again.

The finalize message is sent **at least once, not exactly once**. Two workers that finish at almost the same moment can both see the complete set and both publish. The finalizer handles that.

### Finalizer (`POST /finalize`)

1. Decode `FinalizeJob`. A bad body returns `200`.
2. If `{job}/final/done.json` exists, return `200`.
3. Read the manifest. For each rendition, download its segments in order, run `concat_segments`, and upload `{job}/final/{r}.mp4`. A missing segment returns `500` for retry.
4. Write `done.json` (the rendition keys) and return `204`.

Two concurrent runs write the same keys with the same content, so the result is unchanged.

## Code interfaces

The evals call these. Each service takes its store and publisher as arguments, so tests pass local fakes. Cloud Run builds the real ones from env vars.

| Module | Interface |
|---|---|
| `adapters.store` (new lib `libs/adapters`, moved from `worker.storage`) | `ObjectStore`: `download`, `upload`, `exists`, `list(prefix)`, `read_text`, `write_text`. A missing key raises `ObjectMissing`. `LocalStore(root)` for tests, `GcsStore(bucket)` in Cloud Run. |
| `adapters.pubsub` | `Publisher.publish(topic, data)` raises if the publish fails. `MemoryPublisher` records `messages: list[(topic, data)]`. `PubSubPublisher` in Cloud Run. |
| `contracts.paths` | adds `source_key(job)` = `{job}/source.mp4`, `job_from_source_key(name)` (job ID or `None`), `manifest_key`, `tasks_published_key`, `done_key` = `{job}/final/done.json` |
| `contracts.manifest` | `Manifest(segments: int, renditions: tuple[str, ...])` with `to_json` / `from_json` |
| `splitter.app` | `create_app(raw, work, publisher, tasks_topic)`. Env: `RAW_BUCKET`, `WORK_BUCKET`, `TASKS_TOPIC`. |
| `worker.app` | `create_app(store, publisher, finalize_topic)`. Env: `WORK_BUCKET`, `FINALIZE_TOPIC`. A job with no manifest skips the fan-in check. |
| `finalizer.app` | `create_app(store)`. Env: `WORK_BUCKET`. `done.json` is `{"outputs": {rendition: key}}`. |

## Decisions

1. **At-least-once finalize, with an idempotent finalizer.** A create-only claim (`if_generation_match=0`) would send the message exactly once. But a worker killed between claiming and publishing would leave the job unfinished forever: the redelivered task would find the claim and skip. Duplicates cost one extra concat, and a lost message costs the whole job, so this stage accepts duplicates.
2. **Fan-in by listing objects.** No counter to keep in sync. A list costs one Class A operation per finished task. Stage 3 replaces it with a Firestore counter.
3. **Raw uploads get their own bucket.** Eventarc can only filter Cloud Storage events by bucket. A separate bucket keeps the splitter's own writes from triggering it.
4. **One image, `APP` picks the service.** Each Cloud Run service sets `APP=splitter|worker|finalizer`, and the image runs `uvicorn ${APP}.app:create_app`. One build per deploy, and every service runs the same ffmpeg. An env var rather than a container command, so the placeholder image still starts on the first apply.
5. **One Terraform stack that grows.** `infra/` with one file per component (`apis.tf`, `storage.tf`, `worker.tf`, `splitter.tf`, `finalizer.tf`, `budget.tf`). One plan and one teardown. This replaces Stage 1's "one stack per stage" decision.

## Infrastructure added

| Resource | Name | Notes |
|---|---|---|
| API | `eventarc` | |
| Bucket | `{project}-transcode-raw` | 7-day lifecycle, `force_destroy` |
| Service account | `transcode-splitter` | read raw, read/write work, publish to `transcode-tasks` |
| Service account | `transcode-finalizer` | read/write work |
| Service account | `transcode-eventarc` | `run.invoker` on the splitter, `eventarc.eventReceiver` |
| IAM | Cloud Storage service agent | `pubsub.publisher` on the project, needed for Cloud Storage triggers |
| IAM | `transcode-worker` | adds `pubsub.publisher` on `finalize-jobs` |
| IAM | `transcode-push` | adds `run.invoker` on the finalizer |
| Topic | `finalize-jobs`, `finalize-jobs-dlq` | |
| Subscription | `finalize-jobs-push` | OIDC, ack deadline 600 s, 5 attempts |
| Subscriptions | `transcode-tasks-dlq-hold`, `finalize-jobs-dlq-hold` | pull; keep dead-lettered messages 7 days |
| Eventarc trigger | `transcode-uploads` | `google.cloud.storage.object.v1.finalized` on the raw bucket → splitter `/upload` |
| Cloud Run | `transcode-splitter` | 2 vCPU, 4 GiB, concurrency 1, 600 s |
| Cloud Run | `transcode-finalizer` | 2 vCPU, 2 GiB, concurrency 1, 600 s |

The image moves from `…/transcode/worker:<sha>` to `…/transcode/app:<sha>`, and the variable `worker_image` becomes `image`.

## Evals (gate)

Written first, failing, before the code.

| Eval | File | Runs |
|---|---|---|
| Contracts: source-key parsing, marker keys, manifest round-trip | `evals/test_contracts.py` | locally |
| Splitter: a source upload writes segments and the manifest, publishes `segments × renditions` tasks after the manifest, then writes `tasks.published` | `evals/test_splitter_app.py` | locally |
| Splitter: other object names, a repeated event, and a non-video file publish nothing | `evals/test_splitter_app.py` | locally |
| Worker: only the task that completes the set publishes `FinalizeJob`; nothing is published once `done.json` exists | `evals/test_worker_app.py` | locally |
| Worker: a failed finalize publish returns `500` | `evals/test_worker_app.py` | locally |
| Finalizer: one MP4 per rendition at source length and preset size, then `done.json` | `evals/test_finalizer_app.py` | locally |
| Finalizer: a bad body is acked; a missing segment returns `500`; a repeated job does no work | `evals/test_finalizer_app.py` | locally |
| Cloud: an uploaded file yields one MP4 per rendition at source length and preset size | `evals/test_pipeline_cloud.py` | `make verify` |

`make verify JOB=…` runs every cloud eval. The Stage 1 eval still holds for a Stage 2 job, since the worker writes the same segments.

The gate is met when the local evals pass and `make verify` passes on a deployed stack.

## Runbook

Run from the repo root. Stage 1 is torn down, and its local state is gone, so this is a fresh apply. `infra/terraform.tfvars` carries over from Stage 1 (with `image` in place of `worker_image`).

```bash
make test                      # 1. local evals
make infra-init                # 2. providers (the stack moved to infra/)
make infra-plan                # 3. read the plan
make infra-apply               # 4. placeholder image on all three services
make deploy                    # 5. build the app image, point all three services at it
make upload                    # 6. uploads the fixture to raw/{job}/source.mp4; prints the job ID
make verify JOB=…              # 7. waits for done.json, then checks each MP4 (and each segment)
make teardown                  # 8. when done
```

## Risks

- **Cloud Storage trigger IAM.** The trigger fails to create until the Cloud Storage service agent can publish to Pub/Sub. Terraform grants it, and the trigger depends on the grant.
- **Eventarc delivery.** Eventarc delivers through Pub/Sub, with a 10-minute deadline. Splitting is stream copy, so a 30 s fixture takes seconds.
- **Cost of listing.** Each finished task lists its job's outputs. For the fixture, that's 9 list calls per job.
