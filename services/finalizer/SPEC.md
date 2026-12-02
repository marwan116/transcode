# Finalizer

Library `finalizer.concat`. Joins the ordered segments of one rendition into one MP4. Used by the local runner (`scripts/run_local.py`).

## Behaviour

`concat_segments(segments, dst)`:

1. Writes an ffmpeg concat list next to `dst`, in the given order.
2. Runs the concat demuxer with stream copy, plus the `aac_adtstoasc` filter so the audio fits MP4.
3. Deletes the list file and returns `dst`.

## Limits

- Segments must share codec settings and have contiguous timestamps. Worker outputs do.
- ffmpeg failure raises `subprocess.CalledProcessError`.

## Evals

- L3 `evals/test_pipeline.py`: the local run yields one MP4 per rendition at source length and preset size.
