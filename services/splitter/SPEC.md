# Splitter

Cuts an uploaded source into segments, fans out one task per (rendition, segment), and moves the job from `SPLITTING` to `TRANSCODING`. Two modules: the split logic, and an HTTP app that receives upload events. Deployed as `transcode-splitter` (see `infra/SPEC.md`).

## `splitter.app`: `POST /upload`

Input: the body Eventarc sends for a Cloud Storage `object.v1.finalized` event, the object's metadata (`bucket`, `name`, …). Status codes drive Eventarc's retries: `2xx` acks, `5xx` redelivers.

1. Take `name` from the body. If it isn't exactly `{job}/source.mp4` (`contracts.paths.job_from_source_key`), return `200`.
2. If there's no job document for `{job}`, return `200`. Uploads must start at the API.
3. If `{job}/tasks.published` exists in the work bucket, return `200`: the job was already split.
4. Status → `SPLITTING`. Download the source from the raw bucket and split it. If the source is gone, status → `FAILED` (`source_missing`); if ffmpeg can't split it, status → `FAILED` (`not_video`). Either way, return `200`.
5. Upload the segments to `{job}/segments/{index:05d}.ts`.
6. Write `{job}/manifest.json`: the segment count and every rendition in `contracts.presets.RENDITIONS`.
7. Status → `TRANSCODING` with `tasks_total` = segments × renditions.
8. Publish one `TranscodeTask` per (rendition, segment) and wait for each publish to return.
9. Write `{job}/tasks.published` (empty) and return `204`.

The manifest and `tasks_total` exist before the first task is published: the finalizer reads the manifest, and workers count against the total. Any exception returns `500`, and the redelivery starts again from step 2; status changes it has already made are no-ops. Segments and the manifest are rewritten with the same content, and tasks may be published twice, which the worker tolerates.

`create_app(raw, work, publisher, tasks_topic, jobs)`. Arguments left out come from `RAW_BUCKET`, `WORK_BUCKET`, `TASKS_TOPIC` (full topic path), `FIRESTORE_DATABASE` and a Pub/Sub publisher.

## `splitter.split`: `split_source(source, out_dir, segment_seconds=10)`

1. Runs ffmpeg's segment muxer with stream copy (`-c copy`), so nothing is re-encoded.
2. Writes `out_dir/00000.ts`, `00001.ts`, … with timestamps reset per segment, and returns them in order.

Also used by the local runner (`scripts/run_local.py`).

## Limits

- Cuts land on the first keyframe at or after each boundary, so a segment can run up to one keyframe interval past `segment_seconds`.
- The source needs regular keyframes. The splitter doesn't force them.
- The whole source is downloaded to local disk before splitting.

## Evals

- L2 `evals/test_split.py`: segment durations and coverage of the source.
- `evals/test_splitter_app.py`: an upload writes segments and the manifest and publishes 9 tasks, with the manifest and `TRANSCODING` (with its total) before the first publish and the marker after the last. A repeated event, other object names, an unknown job and a malformed event publish nothing; a non-video file and a missing source fail the job.
