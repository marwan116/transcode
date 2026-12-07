# Worker

Does the heavy lifting: transcodes one segment to one rendition per request. The worker whose task completes a job also hands the job to the finalizer.

## Responsibilities

- Transcode one source segment to one rendition preset and store the result.
- Count the task against its job exactly once.
- When the count reaches the job's total, publish `FinalizeJob`.

It runs many copies in parallel, one task per instance, and knows nothing about the job beyond its own task and the job's count.

## Interface

`POST /tasks` receives a `TranscodeTask` in a Pub/Sub push envelope from `transcode-tasks`. A `2xx` acks the message; a `5xx` makes Pub/Sub retry it, and after repeated failures the message moves to the dead-letter topic.

## Behavior

1. Read the task. Drop a malformed task, or one for an unknown rendition, with `200`.
2. Download the segment. If it's missing, drop the task with `200`: a retry can't bring it back.
3. Transcode it (H.264 and AAC at the preset's size and bitrates) and upload the output.
4. Record the task on the job. If this brings `tasks_done` to `tasks_total`, and the job isn't already finalized, publish `FinalizeJob`.

## Guarantees

- A redelivered task redoes the transcode and overwrites the same output, but is counted only once.
- `FinalizeJob` is sent at least once. If the publish fails, the worker returns `500`, and the redelivered task publishes again without counting again. The finalizer tolerates duplicates.
- ffmpeg gets 480 s per task, inside Pub/Sub's 600 s push deadline. A slower task fails and is retried.

## Failure handling

ffmpeg and storage or Firestore errors return `500` for a retry. A worker killed mid-task never replies, and Pub/Sub redelivers the task.

## Code and tests

- `worker.app`: the HTTP handler. `create_app(store, publisher, finalize_topic, jobs)`. Without arguments it reads `WORK_BUCKET`, `FINALIZE_TOPIC` and `FIRESTORE_DATABASE`.
- `worker.transcode`: `transcode_segment`, the ffmpeg command, also used by the local runner.
- Deployed as `transcode-worker` (see `infra/SPEC.md`). The image runs as a non-root user, because it handles untrusted media.
- Tests: `evals/test_renditions.py`, `evals/test_worker_app.py`, `evals/test_mvp_cloud.py` (deployed).
