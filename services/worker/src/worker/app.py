"""HTTP entry point for Pub/Sub push deliveries to the worker.

Status codes control Pub/Sub's retries. 2xx acks the message. 5xx makes Pub/Sub
redeliver it, and after max_delivery_attempts the message goes to the
dead-letter topic. Bad input and missing segments get 2xx, since a retry
cannot fix them.

After each output, the worker checks whether its job is complete and, if so,
publishes FinalizeJob (the fan-in rule is in docs/stages/02-pipeline.md).

Run with: uvicorn worker.app:create_app --factory   (needs WORK_BUCKET and FINALIZE_TOPIC).
"""

import logging
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request, Response

from adapters.env import required_env
from adapters.pubsub import BadPush, Publisher, PubSubPublisher, decode_push
from adapters.store import GcsStore, ObjectMissing, ObjectStore
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import done_key, manifest_key, rendition_prefix, rendition_segment_key, segment_key
from contracts.presets import by_name
from worker.transcode import TranscodeError, transcode_segment

FFMPEG_TIMEOUT_S = 480  # under the 600 s push deadline, with room for upload

log = logging.getLogger("worker")


def create_app(
    store: ObjectStore | None = None,
    publisher: Publisher | None = None,
    finalize_topic: str | None = None,
) -> FastAPI:
    """Build the app. Arguments left out come from WORK_BUCKET, FINALIZE_TOPIC and Pub/Sub."""
    store = store or GcsStore(required_env("WORK_BUCKET"))
    publisher = publisher or PubSubPublisher()
    finalize_topic = finalize_topic or required_env("FINALIZE_TOPIC")
    app = FastAPI()

    @app.post("/tasks")
    async def handle_task(request: Request) -> Response:
        task = _decode_task(await request.json())
        if task is None:
            return Response(status_code=200)  # acked and dropped: retrying cannot fix a bad body
        response = _run_task(store, task)
        if response.status_code != 204:
            return response
        return _signal_if_complete(store, publisher, finalize_topic, task.job_id)

    return app


def _decode_task(envelope: object) -> TranscodeTask | None:
    try:
        task = TranscodeTask.from_json(decode_push(envelope))
        by_name(task.rendition)
        return task
    except (BadPush, KeyError, TypeError, ValueError) as exc:
        log.warning("dropping malformed task: %s", exc)
        return None


def _run_task(store: ObjectStore, task: TranscodeTask) -> Response:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.ts"
        dst = Path(tmp) / "out.ts"
        try:
            store.download(segment_key(task.job_id, task.segment_index), src)
        except ObjectMissing:
            log.error("segment missing for %s; acking", task)
            return Response(status_code=200)
        try:
            transcode_segment(src, by_name(task.rendition), dst, timeout=FFMPEG_TIMEOUT_S)
        except TranscodeError as exc:
            log.error("transcode failed for %s: %s", task, exc)
            return Response(status_code=500)
        store.upload(dst, rendition_segment_key(task.job_id, task.rendition, task.segment_index))
    return Response(status_code=204)


def _signal_if_complete(store: ObjectStore, publisher: Publisher, topic: str, job_id: str) -> Response:
    """Publish FinalizeJob when every output exists and the job isn't finalized yet.

    Two workers can both see the full set and both publish; the finalizer skips
    a job whose done.json exists. A failed publish returns 500, so the task is
    redelivered and this check runs again.
    """
    try:
        manifest = Manifest.from_json(store.read_text(manifest_key(job_id)))
    except ObjectMissing:
        return Response(status_code=204)  # no manifest: a hand-published job with no fan-in
    produced = sum(len(store.list(rendition_prefix(job_id, r))) for r in manifest.renditions)
    if produced < manifest.task_count or store.exists(done_key(job_id)):
        return Response(status_code=204)
    try:
        publisher.publish(topic, FinalizeJob(job_id).to_json())
    except Exception as exc:  # noqa: BLE001 -- any publish failure is worth a retry
        log.error("finalize publish failed for %s: %s", job_id, exc)
        return Response(status_code=500)
    log.info("job %s complete: published FinalizeJob", job_id)
    return Response(status_code=204)
