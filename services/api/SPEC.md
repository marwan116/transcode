# API

The front door for jobs. A client asks the API for a job, uploads its video with what the API hands back, then asks the API how the job is going. The API never touches video bytes.

## Responsibilities

- Create a job and give the client a way to upload its source, and nothing else.
- Report a job's status, progress and, once it's done, where to download the results.

The splitter, worker and finalizer move a job forward. The API only ever writes the first status, `AWAITING_UPLOAD`.

## Interface

`POST /v1/jobs` creates a job. The response holds the job ID and a signed upload policy. Cloud Storage enforces the policy: one object at exactly `{job}/source.mp4` in the raw bucket, a `video/*` content type, 1 byte to 2 GiB, within 15 minutes. The client posts the policy's fields and the file straight to Cloud Storage.

`GET /v1/jobs/{job_id}` returns the job's status, progress (`tasks_done`, `tasks_total`, `percent`), any error, and, once the job is `DONE`, one signed download link per rendition, each valid for an hour. An unknown job is `404`.

## Behavior

- Signing comes before the job is written, so a signing failure leaves no orphan job.
- `percent` stays below 100 until the job is `DONE` (see `contracts.status.percent`).
- Every read carries an `ETag` of the stored job, so a client polling an unchanged job gets `304`. Freshly signed links on the same outputs don't count as a change.

## Access

The service is private: Cloud Run admits only callers whose identity token it accepts. End users and their limits come in Stage 4 ([docs/stages/04-public.md](../../docs/stages/04-public.md)).

The API signs as its own service account. A signed URL acts with its signer's permissions, so the account needs create rights on the raw bucket and read rights on the work bucket (see `infra/SPEC.md`).

## Code and tests

- `api.app`: `create_app(jobs, signer)`. Without arguments it reads `FIRESTORE_DATABASE`, `RAW_BUCKET` and `WORK_BUCKET`.
- It uses the job store and signer in `libs/adapters`.
- Tests: `evals/test_api_app.py` (local), `evals/test_jobs_cloud.py` (deployed).
