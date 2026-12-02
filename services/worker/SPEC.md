# Worker

Library `worker.transcode`. Transcodes one source segment to one rendition. Used by the local runner (`scripts/run_local.py`).

## Behaviour

`transcode_segment(src, rendition, dst)`:

1. Scales the video to fit the preset frame and pads it to fill the frame, so the aspect ratio holds.
2. Encodes H.264 with libx264 `veryfast` at the preset's video bitrate, and AAC at its audio bitrate.
3. Writes `dst` as MPEG-TS, so segments can later be joined by stream copy, and returns `dst`.

## Limits

- ffmpeg failure raises `subprocess.CalledProcessError`.

## Evals

- L2 `evals/test_renditions.py`: each preset's output matches its size, codec and duration.
