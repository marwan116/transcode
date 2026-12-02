# Gateway

Target design. Nothing in this file is built; each stage doc in `docs/stages/` takes the part it builds.

Managed gateway in front of the API. It authenticates callers and applies coarse request limits. Per-user limits are enforced in the API, which is where the user's identity and shared counters live. The gateway never touches media bytes.

## Decision to confirm

A gateway can verify a Firebase ID token, but it cannot count requests per user across instances without shared state. Two options:

| Option | Verifies Firebase JWT | Per-user limits | Scales to zero | Monthly floor |
|---|---|---|---|---|
| **A. Managed gateway (API Gateway) + limits in the API (Firestore counters)** | yes | in the API, via Firestore transactions | yes | $0 |
| B. Envoy-based gateway + Redis rate-limit service | yes | at the edge, token bucket | no | Memorystore Redis, roughly $35/month minimum |
| C. Cloud Armor on an external HTTPS load balancer | no (IP only) | IP only | no | load balancer, roughly $18/month+ |

Recommendation: **A**. It matches the ephemeral, scale-to-zero project. Option B becomes worth it when limits must be enforced before a request reaches the API.

## Responsibilities

- Verify the Firebase ID token (`Authorization: Bearer <jwt>`). Reject with `401` when missing, expired or invalid.
- Route `/v1/*` to the API service. Reject unknown paths with `404`.
- Reject request bodies over 64 KiB. Job creation sends only a small JSON body; uploads never pass through here.
- Pass the verified `sub` (Firebase uid) to the API in a header the caller cannot set.

## Config

`openapi.yaml`, beside this file, is the draft gateway config (API Gateway uses an OpenAPI 2.0 document). It holds the routes, the JWT security definition and the backend address. Deploy it as an API Gateway config; the API service stays private to the gateway.

## Limits

Limits are enforced by the API and configured per environment.

| Limit | Default | Enforced by | Response |
|---|---|---|---|
| Job creations per user | 5 per hour, 20 per day | API (Firestore counter) | `429`, `Retry-After` |
| Active jobs per user | 2 | API (count of non-terminal jobs) | `429` with code `too_many_active_jobs` |
| Status polls per user | 60 per minute | API (Firestore counter, sliding window) | `429`, `Retry-After` |
| Source upload size | 2 GiB | GCS signed POST policy | upload refused by GCS |
| Source duration | 60 minutes | splitter (ffprobe check) | job `FAILED`, `error.code=too_long` |
| Anonymous requests | none allowed | gateway (`401`) | `401` |

Every `429` carries `Retry-After` in seconds. Successful responses on limited routes carry `X-RateLimit-Remaining`.

## Failure modes

| Case | Result |
|---|---|
| Firebase JWKS unreachable | Gateway serves cached keys. Once the cache expires, `503`. |
| Firestore unavailable during the limit check | Fail closed on job creation (`503`). Allow status polls (serve from cache for up to 30 s). |
| Abuse burst | Per-user limits cap spend. The kill switch is `max-instances=0` on the API service and disabling the gateway config. |

## Cost notes

- API Gateway is billed per call, with a free tier of about 2 million calls per month (verify against current pricing).
- Firestore limit checks cost one transaction per job creation. Polls use reads only.
- Option C's load balancer is the only option with a monthly floor, which is why it is not recommended here.

## Evals

- L4 API and security (planned): unauthenticated call returns `401`; a second user's job returns `404`; the 61st poll in a minute returns `429` with `Retry-After`; the 6th job creation in an hour returns `429`.

## Status

Config draft in `openapi.yaml`. Not deployed.
