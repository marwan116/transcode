# Worker service

Cloud Run service `transcode-worker`. Transcodes one source segment to one rendition. Stateless: no database, so a repeated delivery re-runs the task and overwrites the same output key.

## Trigger

Pub/Sub push subscription `transcode-tasks-push` → `POST /tasks`. The body is a `TranscodeTask` in the Pub/Sub envelope.

## Input and output

- Reads `{job_id}/segments/{index:05d}.ts` from the bucket named by `WORK_BUCKET`.
- Writes `{job_id}/{rendition}/{index:05d}.ts` to the same bucket (MPEG-TS, H.264, AAC).

## Behaviour

1. Decode the envelope and the task, and look up the rendition. A malformed body or unknown rendition returns `200` and is dropped with a log line. A `200` acks the message, so it never reaches the dead-letter topic.
2. Download the source segment. If it's missing, return `200`: a retry can't fix it.
3. Transcode with `worker.transcode.transcode_segment` (scale and pad to the preset frame, libx264 `veryfast`, AAC).
4. Upload the output and return `204`.

## Retry and failure

| Case | Result |
|---|---|
| ffmpeg fails or runs past 480 s | Return `500`. Pub/Sub retries with backoff. After 5 attempts, the dead-letter topic receives the task. |
| Input segment missing | Return `200`, log an error. |
| Instance killed mid-task | No response. Pub/Sub redelivers and the task runs from scratch. |
| Duplicate delivery | The task runs again and overwrites the same output key. |

## Constraints

- ffmpeg runs under a 480 s timeout per task, inside the 600 s push deadline.
- The worker processes untrusted media. The image runs as a non-root user with no secrets beyond its service account.
- One task per instance (`concurrency=1`), because ffmpeg uses the cores. 2 vCPU, 2 GiB.

## Code

| Module | Does |
|---|---|
| `worker.app` | FastAPI app, `POST /tasks`, maps outcomes to status codes |
| `worker.transcode` | ffmpeg command for one segment and one preset |
| `worker.storage` | `LocalStore` (tests) and `GcsStore` (Cloud Run), download and upload by key |

## Evals

- L2 `evals/test_renditions.py`: each preset's output matches its size, codec and duration.
- `evals/test_worker_app.py`: valid task writes the right output; malformed body, unknown rendition and missing segment are acked; ffmpeg failure returns `500`.
- `evals/test_mvp_cloud.py` (`make verify`): every rendition segment of a published job matches its preset on a deployed stack.
