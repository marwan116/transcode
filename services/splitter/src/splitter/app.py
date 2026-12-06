"""HTTP entry point for Eventarc: an upload to the raw bucket becomes segments and tasks.

Eventarc delivers the Cloud Storage "object finalized" event as a CloudEvent;
the body is the object's metadata. 2xx acks the event and 5xx makes Eventarc
redeliver it. Objects that aren't {job}/source.mp4, repeated events and files
ffmpeg can't split are acked, since a retry can't change them.

Run with: uvicorn splitter.app:create_app --factory
          (needs RAW_BUCKET, WORK_BUCKET and TASKS_TOPIC).
"""

import logging
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request, Response

from adapters.env import required_env
from adapters.pubsub import Publisher, PubSubPublisher
from adapters.store import GcsStore, ObjectMissing, ObjectStore
from contracts.manifest import Manifest
from contracts.messages import TranscodeTask
from contracts.paths import job_from_source_key, manifest_key, segment_key, source_key, tasks_published_key
from contracts.presets import RENDITIONS
from splitter.split import split_source

log = logging.getLogger("splitter")


def create_app(
    raw: ObjectStore | None = None,
    work: ObjectStore | None = None,
    publisher: Publisher | None = None,
    tasks_topic: str | None = None,
) -> FastAPI:
    """Build the app. Arguments left out come from RAW_BUCKET, WORK_BUCKET, TASKS_TOPIC and Pub/Sub."""
    raw = raw or GcsStore(required_env("RAW_BUCKET"))
    work = work or GcsStore(required_env("WORK_BUCKET"))
    publisher = publisher or PubSubPublisher()
    tasks_topic = tasks_topic or required_env("TASKS_TOPIC")
    app = FastAPI()

    @app.post("/upload")
    async def handle_upload(request: Request) -> Response:
        job_id = _job_from_event(await request.json())
        if job_id is None:
            return Response(status_code=200)
        if work.exists(tasks_published_key(job_id)):
            log.info("job %s already split; skipping repeated event", job_id)
            return Response(status_code=200)
        return _split_and_publish(raw, work, publisher, tasks_topic, job_id)

    return app


def _job_from_event(body: object) -> str | None:
    name = body.get("name") if isinstance(body, dict) else None
    job_id = job_from_source_key(name) if isinstance(name, str) else None
    if job_id is None:
        log.info("ignoring object %r", name)
    return job_id


def _split_and_publish(raw: ObjectStore, work: ObjectStore, publisher: Publisher, topic: str, job_id: str) -> Response:
    """Split the source, then write the manifest, publish every task and write the marker, in that order."""
    with tempfile.TemporaryDirectory() as tmp:
        segments = _split(raw, job_id, Path(tmp))
        if not segments:
            return Response(status_code=200)  # missing or not a video: a retry can't fix it
        for index, segment in enumerate(segments):
            work.upload(segment, segment_key(job_id, index))
    manifest = Manifest(segments=len(segments), renditions=tuple(r.name for r in RENDITIONS))
    work.write_text(manifest_key(job_id), manifest.to_json())
    for rendition in manifest.renditions:
        for index in range(manifest.segments):
            publisher.publish(topic, TranscodeTask(job_id, rendition, index).to_json())
    work.write_text(tasks_published_key(job_id), "")
    log.info("job %s: %d segments, %d tasks published", job_id, manifest.segments, manifest.task_count)
    return Response(status_code=204)


def _split(raw: ObjectStore, job_id: str, tmp: Path) -> list[Path]:
    """Download and split the source. Return no segments if it's gone or ffmpeg can't split it."""
    source = tmp / "source.mp4"
    try:
        raw.download(source_key(job_id), source)
        return split_source(source, tmp / "segments")
    except ObjectMissing:
        log.error("job %s: source is gone", job_id)
    except subprocess.CalledProcessError as exc:
        log.error("job %s: source is not a splittable video: %s", job_id, exc)
    return []
