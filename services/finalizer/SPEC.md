# Finalizer

Joins each rendition's segments into one MP4 and marks the job done. Two modules: the join logic, and an HTTP app that receives `FinalizeJob`. Deployed as `transcode-finalizer` (see `infra/SPEC.md`).

## `finalizer.app`: `POST /finalize`

Input: a Pub/Sub push envelope around a `FinalizeJob`. `2xx` acks; `5xx` makes Pub/Sub redeliver.

1. Decode the job. A malformed body returns `200`.
2. If `{job}/final/done.json` exists, return `200`. `FinalizeJob` can arrive more than once.
3. Read `{job}/manifest.json`. If it's missing, return `200`.
4. For each rendition, in its own temp directory: download segments `0 … segments-1` in order, join them with `concat_segments`, and upload `{job}/final/{rendition}.mp4`.
5. Write `done.json` as `{"outputs": {rendition: key}}` and return `204`.

A missing segment or a failed join returns `500`, and `done.json` is not written. Two concurrent runs write the same keys with the same content.

`create_app(store)`. Without a store, it uses the bucket in `WORK_BUCKET`.

## `finalizer.concat`: `concat_segments(segments, dst)`

1. Writes an ffmpeg concat list next to `dst`, in the given order.
2. Runs the concat demuxer with stream copy, plus `aac_adtstoasc` so the audio fits MP4.
3. Deletes the list file and returns `dst`.

Also used by the local runner (`scripts/run_local.py`).

## Limits

- Segments must share codec settings and have contiguous timestamps. Worker outputs do.
- Disk use is one rendition's segments plus its MP4 at a time.

## Evals

- L3 `evals/test_pipeline.py`: the local run yields one MP4 per rendition at source length and preset size.
- `evals/test_finalizer_app.py`: the MP4 matches the preset size and source length and `done.json` lists it; a repeated job does no work; a missing segment returns `500`; a malformed body is acked.
