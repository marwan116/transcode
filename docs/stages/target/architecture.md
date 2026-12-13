# Target architecture

The system the stages build toward. Nothing here is built unless its component has a `SPEC.md`; each stage doc in `docs/stages/` takes the part it builds.

Async video transcoding on Google Cloud, open to anyone with the UI URL and a Google account. A user uploads a video, the job runs asynchronously, and the UI polls for progress until the outputs are ready.

Built on Cloud Run and Pub/Sub. Scales to zero, so an idle project costs close to nothing.

## Diagram

```
 Browser (UI, Firebase Hosting)                              Google account sign-in
   │  1. sign in ───────────────────────────────────────────► Firebase Auth
   │  2. POST /v1/jobs  (Bearer ID token)
   ▼
 [Gateway: API Gateway]   verifies JWT, body size cap, routes /v1/*
   ▼
 [API]  per-user limits (Firestore), creates job, returns signed upload policy
   │  3. browser POSTs the video straight to GCS  (gateway and API stay off the media path)
   ▼
 GCS raw/{job}/source.mp4 ──Eventarc: object finalized──► [Splitter]
                                                            │  probe, check length, cut segments
                                                            ▼
                                                 GCS work/{job}/segments/
                                                            │  one message per (rendition, segment)
                                                            ▼
                                         Pub/Sub topic transcode-tasks
                                                            │  push subscription (HTTP POST)
                                                            ▼
                                              [Worker] × N, concurrency 1
                                                            │  writes GCS work/{job}/{rendition}/
                                                            │  Firestore transaction: done counter
                                                            │  last task only
                                                            ▼
                                         Pub/Sub topic finalize-jobs
                                                            ▼
                                              [Finalizer]  concat ──► GCS outputs/{job}/final/
                                                            ▼
                                                  Firestore: status = DONE

 UI polls GET /v1/jobs/{job} every 2 s (backs off to 10 s) until DONE or FAILED.
```

## Components

| Component | Runs on | Public? | Spec |
|---|---|---|---|
| UI | Firebase Hosting | yes | [04-public.md](../04-public.md) |
| Gateway | API Gateway | yes, auth required | [04-public.md](../04-public.md) |
| API | Cloud Run `transcode-api` | no, gateway only | [services/api/SPEC.md](../../../services/api/SPEC.md) |
| Splitter | Cloud Run `transcode-splitter` | no, Eventarc only | [services/splitter/SPEC.md](../../../services/splitter/SPEC.md) |
| Worker | Cloud Run `transcode-worker` | no, Pub/Sub only | [services/worker/SPEC.md](../../../services/worker/SPEC.md) |
| Finalizer | Cloud Run `transcode-finalizer` | no, Pub/Sub only | [services/finalizer/SPEC.md](../../../services/finalizer/SPEC.md) |
| Contracts | library | n/a | [libs/contracts/SPEC.md](../../../libs/contracts/SPEC.md) |
| Adapters | library | n/a | [libs/adapters/SPEC.md](../../../libs/adapters/SPEC.md) |

## Decisions

1. **Identity: Firebase Auth, email-link sign-in.** Outside users need an account without a GCP role. Firebase issues the ID token the gateway verifies. No passwords are stored, and no OAuth client is needed, so Terraform configures all of it.
2. **Gateway authenticates; the API rate-limits per user.** Per-user counters need shared state. Firestore keeps it scale-to-zero. Redis would move the limit to the edge at a monthly floor. See the gateway spec for the options.
3. **Uploads bypass the gateway.** The browser POSTs to GCS with a signed policy. Bytes never pass through Cloud Run, so the cost is storage, not compute.
4. **Polling, not push, for progress.** The UI polls `GET /v1/jobs/{id}` with ETags, so most polls return `304`. Server-sent events can replace it later.
5. **Push, not pull, for tasks.** Pub/Sub pushes each task to the worker's HTTP endpoint, so Cloud Run autoscaling tracks the backlog.
6. **Fan-in by counter.** The worker that finishes the last task publishes `FinalizeJob`. A Firestore transaction makes this exactly-once per job.
7. **Source length cap of 60 minutes.** The splitter loads the whole source into instance memory. Streaming segmentation would lift the cap.
8. **Retention: 7 days.** Raw and output buckets have lifecycle rules, so public users can't fill storage.

## Limits

Defaults for the learning project. Stage 4 takes the job-creation limits ([04-public.md](../04-public.md#limits)); the rest are later.

- 2 GiB and 60 minutes per source
- 5 job creations per hour, 20 per day
- 2 active jobs per user
- 60 status polls per minute per user

## Job state

```
AWAITING_UPLOAD → SPLITTING → TRANSCODING → FINALIZING → DONE
       │               │            │             │
       └───────────────┴────────────┴─────────────┴──→ FAILED (error set)
```

Firestore layout:

```
jobs/{job_id}              owner_uid, status, renditions[], tasks_total, tasks_done,
                           error, created_at, updated_at, etag
jobs/{job_id}/tasks/{id}   rendition, segment_index, state, attempts   (id = "{rendition}-{index:05d}")
limits/{uid}               hour_window, hour_count, day_window, day_count, poll_window, poll_count
```

## Data flow contract

Message bodies and object keys are in [libs/contracts/SPEC.md](../../../libs/contracts/SPEC.md). Every service imports them, so the names match.
