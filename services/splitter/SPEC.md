# Splitter

Turns one uploaded video into the work for a job. It cuts the source into segments, records how much work there is, and hands out one transcode task per segment and rendition.

## Responsibilities

- React to a finished upload of `{job}/source.mp4` in the raw bucket, for a job the API created.
- Cut the source into segments without re-encoding, and store them in the work bucket.
- Write the job's manifest and set its task total, then publish its tasks.
- Move the job to `SPLITTING`, then `TRANSCODING`, or to `FAILED` if the upload can't be used.

It doesn't transcode, and it doesn't decide when a job is finished.

## Interface

`POST /upload` receives the Cloud Storage "object finalized" event that Eventarc delivers. A `2xx` response tells Eventarc the event is handled; a `5xx` asks for a retry.

## Behavior

1. Ignore the event, with `200`, unless it names `{job}/source.mp4` for a job the API knows, and the job hasn't already been split.
2. Mark the job `SPLITTING`, download the source, and split it into segments of about 10 seconds.
3. If the source is gone or isn't a video, mark the job `FAILED` with a reason, and stop with `200`. A retry wouldn't help.
4. Upload the segments and the manifest, then mark the job `TRANSCODING` with its task total.
5. Publish every task, then write the `tasks.published` marker and return `204`.

The manifest and the total come before the first task, because workers count against the total and the finalizer reads the manifest.

## Guarantees

- Repeating an event is safe. The marker stops a second split. A crash part-way through redoes the work with identical results, and a task published twice is harmless downstream.
- Cuts land on keyframes, so a segment can run up to one keyframe interval past 10 seconds. The source needs regular keyframes.

## Code and tests

- `splitter.app`: the HTTP handler. `create_app(raw, work, publisher, tasks_topic, jobs)`. Without arguments it reads `RAW_BUCKET`, `WORK_BUCKET`, `TASKS_TOPIC` and `FIRESTORE_DATABASE`.
- `splitter.split`: `split_source`, the ffmpeg cut, also used by the local runner.
- Deployed as `transcode-splitter` (see `infra/SPEC.md`).
- Tests: `evals/test_split.py`, `evals/test_splitter_app.py`.
