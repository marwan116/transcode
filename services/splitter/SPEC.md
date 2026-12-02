# Splitter

Library `splitter.split`. Cuts a source video into segments without re-encoding. Used by the local runner (`scripts/run_local.py`) and the Stage 1 publish script (`scripts/mvp_publish.py`).

## Behaviour

`split_source(source, out_dir, segment_seconds=10)`:

1. Runs ffmpeg's segment muxer with stream copy (`-c copy`), so nothing is re-encoded.
2. Writes `out_dir/00000.ts`, `00001.ts`, … with timestamps reset per segment.
3. Returns the segment paths in order.

## Limits

- Cuts land on the first keyframe at or after each boundary, so a segment can run up to one keyframe interval past `segment_seconds`.
- The source needs regular keyframes. The splitter doesn't force them.
- ffmpeg failure raises `subprocess.CalledProcessError`.

## Evals

- L2 `evals/test_split.py`: segment durations and coverage of the source.
