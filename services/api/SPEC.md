# API

The front door for jobs. A signed-in person asks the API for a job, uploads their video with what the API hands back, then asks the API how the job is going. The API never touches video bytes.

## Responsibilities

- Know who is calling, and show each person only their own jobs.
- Create a job, within the caller's limits, and give them a way to upload its source.
- Report a job's status, progress and, once it's done, where to download the results.

The splitter, worker and finalizer move a job forward. The API only ever writes the first status, `AWAITING_UPLOAD`.

## Who is calling

The API is built to run behind API Gateway, which checks the caller's ID token and passes its claims in the `X-Apigateway-Api-Userinfo` header. The API takes the user's ID from that header's `sub` claim and trusts it, so it must be deployed where nothing but the gateway can reach it. A request without the header, or with an unreadable one, is `401`.

## Interface

`POST /v1/jobs` creates a job owned by the caller. The response holds the job ID and a signed upload policy. Cloud Storage enforces the policy: one object at exactly `{job}/source.mp4` in the raw bucket, a `video/*` content type, 1 byte to 2 GiB, within 15 minutes. The client posts the policy's fields and the file straight to Cloud Storage.

`GET /v1/jobs` lists the caller's jobs, newest first, at most 50, without download links.

`GET /v1/jobs/{job_id}` returns the job's status, progress (`tasks_done`, `tasks_total`, `percent`), any error, and, once the job is `DONE`, one signed download link per rendition, each valid for an hour. Someone else's job is `404`, exactly like a job that doesn't exist.

## Limits

Each person may start 5 jobs an hour and 20 a day, and have 2 active at once (rules in `contracts.limits`). A refused create is `429` with a `code` (`too_many_jobs` or `too_many_active_jobs`), and `Retry-After` when the wait is known. The job store checks and creates in one step, so concurrent requests can't slip past a limit.

## Behavior

- Signing comes before the job is written, so a signing failure leaves no orphan job.
- `percent` stays below 100 until the job is `DONE` (see `contracts.status.percent`).
- Every read carries an `ETag` of the stored job, so a client polling an unchanged job gets `304`. Freshly signed links on the same outputs don't count as a change.
- With `UI_ORIGIN` set, the API answers browser CORS checks for that origin only, and lets the page read `ETag`, `Retry-After` and `Location`.

## Signing

The API signs as its own service account. A signed URL acts with its signer's permissions, so the account needs create rights on the raw bucket and read rights on the work bucket (see `infra/SPEC.md`).

## Code and tests

- `api.app`: `create_app(jobs, signer, ui_origin)`. Without arguments it reads `FIRESTORE_DATABASE`, `RAW_BUCKET`, `WORK_BUCKET` and, optionally, `UI_ORIGIN`.
- It uses the job store and signer in `libs/adapters`.
- Tests: `evals/test_api_app.py` (local), `evals/test_jobs_cloud.py` (deployed).
