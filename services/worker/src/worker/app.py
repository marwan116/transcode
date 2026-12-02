"""HTTP entry point for Pub/Sub push deliveries to the worker.

Status codes control Pub/Sub's retries. 2xx acks the message. 5xx makes Pub/Sub
redeliver it, and after max_delivery_attempts the message goes to the
dead-letter topic. Bad input and missing segments get 2xx, since a retry
cannot fix them.

Run with: uvicorn worker.app:create_app --factory   (needs WORK_BUCKET).
"""

import base64
import binascii
import logging
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request, Response

from contracts.messages import TranscodeTask
from contracts.paths import rendition_segment_key, segment_key
from contracts.presets import by_name
from worker.storage import GcsStore, ObjectStore, SegmentMissing
from worker.transcode import TranscodeError, transcode_segment

FFMPEG_TIMEOUT_S = 480  # under the 600 s push deadline, with room for upload

log = logging.getLogger("worker")


def create_app(store: ObjectStore | None = None) -> FastAPI:
    """Build the app. Without an explicit store, use GCS bucket WORK_BUCKET."""
    if store is None:
        store = GcsStore(_required_env("WORK_BUCKET"))
    app = FastAPI()

    @app.post("/tasks")
    async def handle_task(request: Request) -> Response:
        task = _decode_task(await request.json())
        if task is None:
            return Response(status_code=200)  # acked and dropped: retrying cannot fix a bad body
        return _run_task(store, task)

    return app


def _decode_task(envelope: dict) -> TranscodeTask | None:
    try:
        raw = base64.b64decode(envelope["message"]["data"], validate=True).decode()
        task = TranscodeTask.from_json(raw)
        by_name(task.rendition)
        return task
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        log.warning("dropping malformed task: %s", exc)
        return None


def _run_task(store: ObjectStore, task: TranscodeTask) -> Response:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.ts"
        dst = Path(tmp) / "out.ts"
        try:
            store.download(segment_key(task.job_id, task.segment_index), src)
        except SegmentMissing:
            log.error("segment missing for %s; acking", task)
            return Response(status_code=200)
        try:
            transcode_segment(src, by_name(task.rendition), dst, timeout=FFMPEG_TIMEOUT_S)
        except TranscodeError as exc:
            log.error("transcode failed for %s: %s", task, exc)
            return Response(status_code=500)
        store.upload(dst, rendition_segment_key(task.job_id, task.rendition, task.segment_index))
    return Response(status_code=204)


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} must be set")
    return value
