# API

Target design. Nothing in this file is built; each stage doc in `docs/stages/` takes the part it builds.

Cloud Run service `transcode-api`. Creates jobs, issues signed upload policies, and reports job status and progress. It never touches media bytes. It is private: only the gateway can call it.

## Auth

Every request carries a Firebase ID token, verified by the gateway. The API reads the uid from the `X-Verified-Sub` header the gateway sets. The API rejects any request without that header.

## Endpoints

| Method | Path | Body | Response |
|---|---|---|---|
| `POST` | `/v1/jobs` | `{"renditions": ["1080p","720p"]}` (optional, default all three) | `202` with `job_id` and `upload_policy` |
| `GET` | `/v1/jobs` | — | `200` with the caller's jobs, newest first, max 50 |
| `GET` | `/v1/jobs/{job_id}` | — | `200` with the job (see below); `404` if not the caller's |

### `POST /v1/jobs` response

```json
{
  "job_id": "j_01HZ...",
  "status": "AWAITING_UPLOAD",
  "upload_policy": {
    "url": "https://storage.googleapis.com/transcode-raw",
    "fields": {"key": "j_01HZ.../source.mp4", "policy": "...", "x-goog-signature": "..."},
    "expires_at": "2026-12-02T12:15:00Z"
  }
}
```

The policy allows one object at exactly `raw/{job_id}/source.mp4`, a `Content-Type` starting with `video/`, a size from 1 byte to 2 GiB, and expires after 15 minutes.

### `GET /v1/jobs/{job_id}` response

```json
{
  "job_id": "j_01HZ...",
  "status": "TRANSCODING",
  "stage": "TRANSCODING",
  "progress": {"tasks_done": 12, "tasks_total": 60, "percent": 20},
  "renditions": ["1080p", "720p", "480p"],
  "outputs": {},
  "error": null,
  "updated_at": "2026-12-02T12:03:11Z"
}
```

- `percent` is 0–99 until the job is `DONE`, then 100. It never shows 100 for a job that isn't finished (see `contracts.status.percent`).
- `outputs` maps each rendition to a signed GET URL, valid for one hour, once `DONE`. Empty before that.
- `error` is `{"code": "...", "message": "..."}` on `FAILED`. Codes: `not_video`, `too_long`, `transcode_failed`, `internal`.
- Responses carry an `ETag` (hash of the body). Requests with a matching `If-None-Match` get `304`.

## Limits

Enforced here, using per-user counters in Firestore. Values are in [gateway design](gateway.md#limits).

- Job creations: 5 per hour, 20 per day. Over the limit: `429`, `Retry-After`.
- Active jobs: 2. Over the limit: `429`, code `too_many_active_jobs`.
- Polls: 60 per minute. Over the limit: `429`, `Retry-After`.

## Behaviour

1. `POST` checks the limits in one Firestore transaction, then writes `jobs/{job_id}` with `owner_uid`, `status=AWAITING_UPLOAD`, and `renditions`.
2. The API signs the upload policy and returns it.
3. The client uploads to GCS. Eventarc starts the splitter, which moves the job to `SPLITTING`.
4. After upload, the API never changes job status. The splitter, worker and finalizer own it.

## Ownership

- Every job has `owner_uid`. Reads and listing filter on it.
- A job that exists but belongs to someone else returns `404`, not `403`, so job IDs don't leak.

## Failure modes

| Case | Result |
|---|---|
| Firestore unavailable | `503` on `POST` (no job created). `GET` returns `503` too. |
| Upload never arrives | Job stays `AWAITING_UPLOAD`. A sweep marks it `FAILED` with `error.code=upload_timeout` after 24 h (phase 2). |
| Signing fails | `503`. The job is written only after signing succeeds. |

## GCP

- Cloud Run, private ingress, min instances 0, max 5 for the learning project.
- Service account: `roles/datastore.user`, and `roles/iam.serviceAccountTokenCreator` on itself, so it can sign URLs.

## Evals

- L1 status transitions: covered by `evals/test_status.py` (implemented).
- L4 API and security (planned): `401` without a token; another user's job is `404`; the 6th job creation in an hour is `429`; the 61st poll in a minute is `429`; a `304` is returned on matching ETag; signed policy rejects a 2 GiB + 1 byte file in the emulator.
