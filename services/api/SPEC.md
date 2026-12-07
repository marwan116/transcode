# API

Creates jobs and reports their status, progress and download links. It never touches media bytes. Deployed as `transcode-api` (see `infra/SPEC.md`). Private: Cloud Run checks the caller's identity token. End-user auth is Stage 4 ([docs/stages/04-public.md](../../docs/stages/04-public.md)).

## Endpoints

| Method | Path | Response |
|---|---|---|
| `POST` | `/v1/jobs` | `201` and `Location: /v1/jobs/{job_id}`, with the job ID, its status and an upload policy |
| `GET` | `/v1/jobs/{job_id}` | `200` with the job and an `ETag`; `304` if `If-None-Match` matches it; `404` if there's no such job |

### `POST /v1/jobs`

1. Make a job ID (`contracts.job.new_job_id`).
2. Sign an upload policy for exactly `{job_id}/source.mp4` in the raw bucket: 1 byte to 2 GiB, `Content-Type` starting with `video/`, valid for 15 minutes.
3. Create the job document at `AWAITING_UPLOAD`. Signing comes first, so a signing failure leaves no job behind.

```json
{"job_id": "j-3f9c2a7d1e8b4c60", "status": "AWAITING_UPLOAD",
 "upload": {"url": "https://storage.googleapis.com/{raw bucket}/", "fields": {"key": "j-…/source.mp4", "policy": "…", "x-goog-signature": "…"},
            "expires_at": "2026-12-07T12:15:00+00:00"}}
```

The client posts a multipart form to `url`: every field in `fields`, then `Content-Type`, then the file. Cloud Storage enforces the policy.

### `GET /v1/jobs/{job_id}`

```json
{"job_id": "j-…", "status": "TRANSCODING",
 "progress": {"tasks_done": 4, "tasks_total": 9, "percent": 44},
 "outputs": {}, "error": null, "created_at": "…", "updated_at": "…"}
```

- `percent` is `contracts.status.percent` (0–99) until `DONE`, then 100.
- `outputs` maps each rendition to a signed GET URL for its MP4, valid for one hour, once `DONE`. Empty before that.
- `error` is `{"code", "message"}` on `FAILED`.
- The `ETag` hashes the stored job, not the body, so new signatures on the same outputs still return `304`.

The API writes only `AWAITING_UPLOAD`. The splitter, worker and finalizer move the job on.

## Code

| Module | Does |
|---|---|
| `api.app` | FastAPI app, both endpoints, the upload limits and link lifetime as constants |
| `adapters.jobs`, `adapters.signing` | job store and signer (see `libs/adapters/SPEC.md`) |

`create_app(jobs, signer)`. Arguments left out come from `FIRESTORE_DATABASE`, `RAW_BUCKET` and `WORK_BUCKET`.

## Evals

- `evals/test_api_app.py`: create returns `201`, a new job and a policy for exactly `{job}/source.mp4` with the size, type and expiry limits; read returns status and progress, 99% until `DONE`, 100% and signed links when `DONE`, the error on `FAILED`, `404` for an unknown job, and `304` for an unchanged job.
