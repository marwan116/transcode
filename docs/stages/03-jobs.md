# Stage 3: Jobs (an API creates jobs; Firestore tracks status and progress)

Status: done (gate passed 2026-12-06, job `j-09f2aaad68ecedb9`, image `82dc9db`). All five cloud evals passed, the Stage 1 and Stage 2 evals among them. The policy eval first expected `403`; Cloud Storage answers a policy violation with `400 InvalidPolicyDocument`, and the eval was corrected in `2b0df0c`. This page records Stage 3 as it was built.

## Goal

A job is something the system creates and reports on, not something the client invents. The client asks the API for a job, gets its ID and a signed upload policy, uploads, and polls the API for status and progress until it gets download links.

## What changes

```
Stage 2                                         Stage 3
-------                                         -------
make upload: picks j-<time>, writes to GCS      POST /v1/jobs → job ID + signed upload policy      NEW
                                                upload with the policy → raw/{job}/source.mp4
Eventarc → splitter                             Eventarc → splitter: unknown job? ignore           CHANGED
                                                  status SPLITTING → TRANSCODING (tasks_total)
workers: list outputs in GCS to fan in          workers: record task once in Firestore;            CHANGED
                                                  the count that reaches the total publishes
finalizer: done.json                            finalizer: FINALIZING → DONE (outputs)              CHANGED
client polls the bucket for done.json           GET /v1/jobs/{id} → status, progress %, links      NEW
```

## In scope

- API service `transcode-api`: create a job, read a job.
- Firestore database for job state, and a `JobStore` adapter in front of it.
- Splitter, worker and finalizer move the job's status and progress.
- Fan-in by a Firestore counter, replacing the listing of outputs.
- `make upload` goes through the API; `make verify` checks the API's view of the job.

## Out of scope

End-user auth, ownership and per-user limits (Stage 4: the API is private and you call it with your own identity token). Choosing renditions per job (every job gets all three). Listing jobs. Marking a job `FAILED` when its messages are dead-lettered, and sweeping uploads that never arrive (Stage 5). CORS for browser uploads (Stage 4).

## Job state

One Firestore document per job, `jobs/{job_id}`:

| Field | Set by | Meaning |
|---|---|---|
| `status` | each service, see below | `AWAITING_UPLOAD → SPLITTING → TRANSCODING → FINALIZING → DONE`, or `FAILED` |
| `tasks_total` | splitter, with `TRANSCODING` | segments × renditions; 0 before that |
| `tasks_done` | workers | tasks recorded so far |
| `outputs` | finalizer, with `DONE` | `{rendition: object key}` in the work bucket |
| `error` | whoever fails the job | `{code, message}`; codes `not_video`, `source_missing` |
| `created_at`, `updated_at` | store | UTC timestamps |

Each finished task also writes `jobs/{job_id}/tasks/{rendition}-{index:05d}`, so a redelivered task is never counted twice.

| Status | Written by | When |
|---|---|---|
| `AWAITING_UPLOAD` | API | the job is created |
| `SPLITTING` | splitter | an upload event arrives for a known job |
| `TRANSCODING` | splitter | segments and manifest are written, before the first task is published |
| `FINALIZING` | finalizer | a `FinalizeJob` arrives |
| `DONE` | finalizer | every MP4 and `done.json` are written |
| `FAILED` | splitter | the source is missing or isn't a video |

A status only moves forward one step, or to `FAILED` (`contracts.status.check_transition`). Moving to a status the job has already reached is a no-op, so redelivered events and messages are safe.

The GCS markers from Stage 2 stay. `tasks.published` stops a repeated split, and `done.json` stops a repeated finalize. A status alone can't guard either: a splitter that crashed after `SPLITTING` would leave the job stuck.

## Behaviour

### API

| Method | Path | Response |
|---|---|---|
| `POST` | `/v1/jobs` | `201`, `Location: /v1/jobs/{id}`, body below |
| `GET` | `/v1/jobs/{job_id}` | `200` with the job and an `ETag`; `304` if `If-None-Match` matches; `404` if there's no such job |

`POST /v1/jobs`:

```json
{"job_id": "j-3f9c2a7d1e8b4c60", "status": "AWAITING_UPLOAD",
 "upload": {"url": "https://storage.googleapis.com/{raw bucket}/", "fields": {"key": "j-…/source.mp4", "policy": "…", "x-goog-signature": "…"},
            "expires_at": "2026-12-07T12:15:00Z"}}
```

The policy allows one object at exactly `{job}/source.mp4`, a `Content-Type` starting with `video/`, 1 byte to 2 GiB, for 15 minutes. Cloud Storage enforces all three. The client sends every field, plus `Content-Type`, then the file.

`GET /v1/jobs/{job_id}`:

```json
{"job_id": "j-…", "status": "TRANSCODING",
 "progress": {"tasks_done": 4, "tasks_total": 9, "percent": 44},
 "outputs": {}, "error": null, "created_at": "…", "updated_at": "…"}
```

- `percent` is `contracts.status.percent`: 0–99 until `DONE`, then 100.
- `outputs` maps each rendition to a signed GET URL valid for one hour, once `DONE`.
- The `ETag` hashes the job's state, not the response body, so a new signature on the same outputs still returns `304`.

### Splitter (`POST /upload`)

1. Read the object name. Not `{job}/source.mp4`: `200`.
2. No job document: `200`. Uploads must start at the API.
3. `tasks.published` exists: `200`.
4. Status → `SPLITTING`. Download and split. Missing source → `FAILED` (`source_missing`), `200`. Not a video → `FAILED` (`not_video`), `200`.
5. Upload segments, write the manifest, then status → `TRANSCODING` with `tasks_total`.
6. Publish every task, write `tasks.published`, `204`.

`tasks_total` is set before the first publish. Otherwise a fast job could record every task while the total is still 0, and nobody would publish `FinalizeJob`.

### Worker fan-in (after its upload)

1. In one transaction: if `tasks/{task}` doesn't exist, create it and add 1 to `tasks_done`. Read the job.
2. No job document: `204` (a task published by hand). Below the total: `204`. `done.json` exists: `204`.
3. Publish `FinalizeJob`. If it fails, `500`: the task is redelivered, step 1 counts nothing new, and step 3 runs again.

Still at least once: a redelivered last task publishes again, and the finalizer absorbs it.

### Finalizer (`POST /finalize`)

1. Decode `FinalizeJob`. Bad body: `200`. No job document: `200`.
2. `done.json` exists: status → `DONE` with its outputs (a no-op unless the last run crashed between the two writes), `200`.
3. Status → `FINALIZING`. Join each rendition, as in Stage 2. A missing segment or a failed join: `500`.
4. Write `done.json`, then status → `DONE` with `outputs`, `204`.

## Code interfaces

| Module | Interface |
|---|---|
| `contracts.status` | adds `reached(current, target)`: `True` if the job is at `target` or later on the forward path |
| `contracts.job` (new) | `Job` (the fields above), `JobError(code, message)`, `new_job_id()` = `j-` + 16 hex chars, error codes |
| `contracts.messages` | `TranscodeTask.task_id` = `{rendition}-{index:05d}` |
| `adapters.jobs` (new) | `JobStore`: `create(job_id) → Job` (`JobExists` if taken), `get(job_id) → Job \| None`, `advance(job_id, status, *, tasks_total, outputs, error) → bool` (`False` if already reached or terminal; `ValueError` on a skipped step), `record_task(job_id, task_id) → Job` (`JobMissing` if no job). `MemoryJobStore` for evals, `FirestoreJobStore(database)` in Cloud Run. |
| `adapters.signing` (new) | `Signer`: `upload_policy(key, *, max_bytes, content_type_prefix, ttl) → UploadPolicy(url, fields, expires_at)`, `download_url(key, *, ttl) → str`. `FakeSigner` for evals, `GcsSigner(raw_bucket, work_bucket)` in Cloud Run. |
| `api.app` (new) | `create_app(jobs, signer)`. Env: `FIRESTORE_DATABASE`, `RAW_BUCKET`, `WORK_BUCKET`. |
| `splitter.app` | `create_app(raw, work, publisher, tasks_topic, jobs)`. Adds env `FIRESTORE_DATABASE`. |
| `worker.app` | `create_app(store, publisher, finalize_topic, jobs)`. Adds env `FIRESTORE_DATABASE`. |
| `finalizer.app` | `create_app(store, jobs)`. Adds env `FIRESTORE_DATABASE`. |

## Decisions

1. **The API creates the job and its ID.** The client learns the ID before uploading, which Eventarc can't give it. An upload with no job document is ignored, so nothing runs that the API didn't create.
2. **Signed POST policy, not a signed PUT URL.** Only a policy can make Cloud Storage enforce a size range and a content type. It's also what a browser form needs in Stage 4.
3. **The API signs as its own service account.** On Cloud Run there's no key file, so signing calls the IAM `signBlob` API. The API's account needs `iam.serviceAccountTokenCreator` on itself. A signed URL acts with the signer's permissions, so it also needs `objectCreator` on the raw bucket and `objectViewer` on the work bucket.
4. **Fan-in by a counter with one document per task.** The task document makes the count exact under redelivery, and the same count drives progress. Publishing stays at least once, for the reason in Stage 2's decision 1.
5. **Markers stay.** See "Job state".
6. **Job state behind an adapter, tested in memory.** The same pattern as `ObjectStore`. The Firestore emulator would need Java, so `FirestoreJobStore` runs only in the cloud eval.
7. **A named Firestore database, `transcode`.** It's created and destroyed with the stack and leaves the project's `(default)` database free.

## Infrastructure added

| Resource | Name | Notes |
|---|---|---|
| API | `firestore` | |
| Firestore database | `transcode` | Native mode, `var.region`, deleted on teardown |
| Service account | `transcode-api` | `datastore.user`; `objectCreator` on raw; `objectViewer` on work; `serviceAccountTokenCreator` on itself |
| Cloud Run | `transcode-api` | `APP=api`, 1 vCPU, 512 MiB, concurrency 80, max 2 instances; private |
| IAM | splitter, worker and finalizer accounts | add `datastore.user` |
| Env | splitter, worker, finalizer | add `FIRESTORE_DATABASE` |
| Output | `api_url` | used by `make upload` and `make verify` |

You (the project Owner) can call the private API with `gcloud auth print-identity-token`; Owner includes `run.routes.invoke`.

## Evals (gate)

Written first, failing, before the code.

| Eval | File | Runs |
|---|---|---|
| Status: `reached` follows the forward path; `FAILED` reaches only itself | `evals/test_status.py` | locally |
| Job store: create, get, one-step advance, no-op repeat, skipped step raises, terminal states stay, each task counted once | `evals/test_jobs_store.py` | locally |
| API: create returns a job ID and a policy for exactly `{job}/source.mp4` with the size, type and expiry limits | `evals/test_api_app.py` | locally |
| API: read returns status and progress; 100% only when `DONE`; signed links only when `DONE`; `404`; `ETag` and `304` | `evals/test_api_app.py` | locally |
| Splitter: unknown job ignored; status `TRANSCODING` with `tasks_total` before the first publish; non-video → `FAILED` | `evals/test_splitter_app.py` | locally |
| Worker: the task that reaches the total publishes; a redelivered task counts once; unknown job skips fan-in | `evals/test_worker_app.py` | locally |
| Finalizer: status `DONE` with outputs; a repeat after a crash still reaches `DONE`; unknown job does no work | `evals/test_finalizer_app.py` | locally |
| Cloud: a job created through the API reaches `DONE` with 100%, `tasks_done == tasks_total`, and working download links | `evals/test_jobs_cloud.py` | `make verify` |
| Cloud: the upload policy rejects a non-video `Content-Type` | `evals/test_jobs_cloud.py` | `make verify` |

The Stage 2 cloud eval still runs on the same job. The gate is met when the local evals pass and `make verify` passes on a deployed stack.

## Runbook

```bash
make test                      # 1. local evals
make infra-plan                # 2. read the plan: Firestore, the API service, new grants
make infra-apply               # 3. the API runs the placeholder image until deploy
make deploy                    # 4. one image, four services
make upload                    # 5. POST /v1/jobs, upload with the policy; prints the job ID
make verify JOB=…              # 6. polls the API until DONE, then checks the outputs
make teardown                  # 7. when done (deletes the Firestore database too)
```

## Risks

- **Signing permissions.** A missing `serviceAccountTokenCreator` on itself makes `POST /v1/jobs` fail with 500. It's the same kind of grant as the Pub/Sub agent's on `transcode-push`, but on the API's own account.
- **Firestore database names.** A deleted database's name may not be reusable straight away. If a fresh apply right after a teardown fails to create `transcode`, wait a few minutes.
- **Firestore contention.** Every worker writes the same job document. A transaction retries on contention, and the fixture's 9 tasks are far below Firestore's limit of about one write per second per document sustained. Stage 5's load tests will measure where it starts to matter.
