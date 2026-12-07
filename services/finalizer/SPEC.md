# Finalizer

Finishes a job. Once every segment is transcoded, it joins each rendition's segments into one MP4 and marks the job `DONE`.

## Responsibilities

- Join the transcoded segments of each rendition, in order, into one MP4.
- Record the outputs in `done.json`, and on the job when it becomes `DONE`.

## Interface

`POST /finalize` receives a `FinalizeJob` in a Pub/Sub push envelope from `finalize-jobs`. A `2xx` acks the message; a `5xx` makes Pub/Sub retry it.

## Behavior

1. Drop a malformed message, or one for an unknown job, with `200`.
2. If `done.json` already exists, the job is finished. Make sure the job says `DONE` with those outputs, and return `200`.
3. Otherwise, mark the job `FINALIZING`. Read the manifest, then join each rendition's segments by stream copy, without re-encoding, and upload each MP4.
4. Write `done.json`, then mark the job `DONE` with the outputs, and return `204`.

## Guarantees

- `FinalizeJob` can arrive more than once. `done.json` makes every repeat a no-op.
- A crash between writing `done.json` and marking the job `DONE` heals itself: the redelivered message finds `done.json` and only marks the job.
- Two runs at once write the same files with the same content.

## Failure handling

A missing segment or a failed join returns `500`, without writing `done.json`, so Pub/Sub retries.

## Code and tests

- `finalizer.app`: the HTTP handler. `create_app(store, jobs)`. Without arguments it reads `WORK_BUCKET` and `FIRESTORE_DATABASE`.
- `finalizer.concat`: `concat_segments`, the ffmpeg join, also used by the local runner.
- Deployed as `transcode-finalizer` (see `infra/SPEC.md`).
- Tests: `evals/test_pipeline.py`, `evals/test_finalizer_app.py`.
