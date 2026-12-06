# Stage 4: Public (draft)

Status: draft. Carried over from the API's target design. Rework it into a full stage spec when Stage 3 passes its gate. The gateway and UI design is in [target/gateway.md](target/gateway.md) and [target/ui.md](target/ui.md).

## Auth

Every request carries a Firebase ID token, verified by the gateway. The API reads the uid from the `X-Verified-Sub` header the gateway sets, and rejects any request without it. The API's Cloud Run service accepts calls only from the gateway.

## Ownership

- Every job gets `owner_uid` when it's created. Reads and listing filter on it.
- A job that exists but belongs to someone else returns `404`, not `403`, so job IDs don't leak.

## Endpoints added

| Method | Path | Response |
|---|---|---|
| `GET` | `/v1/jobs` | `200` with the caller's jobs, newest first, max 50 |

`POST /v1/jobs` may take `{"renditions": [...]}` (default all three).

## Limits

Enforced in the API with per-user counters in Firestore, checked in the same transaction that creates the job. Values are in the [gateway design](target/gateway.md#limits).

- Job creations: 5 per hour, 20 per day. Over the limit: `429` with `Retry-After`.
- Active jobs: 2. Over the limit: `429`, code `too_many_active_jobs`.
- Polls: 60 per minute. Over the limit: `429` with `Retry-After`.

## Failure modes

| Case | Result |
|---|---|
| Firestore unavailable | `503` on `POST` (no job created) and on `GET`. |
| Upload never arrives | The job stays `AWAITING_UPLOAD`. A sweep marks it `FAILED` with `upload_timeout` after 24 h. |

## Evals (planned, L4)

`401` without a token; another user's job is `404`; the 6th job creation in an hour is `429`; the 61st poll in a minute is `429`.
