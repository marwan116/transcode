"""HTTP entry point for Eventarc: an upload for a known job becomes segments, tasks and a status.

Eventarc delivers the Cloud Storage "object finalized" event as a CloudEvent;
the body is the object's metadata. 2xx acks the event and 5xx makes Eventarc
redeliver it. Objects that aren't {job}/source.mp4, uploads with no job
document, repeated events and files ffmpeg can't split are acked, since a retry
can't change them. A missing or unsplittable source fails the job.

The job's tasks_total is set before the first publish, so workers never count
against a total of 0 (docs/stages/03-jobs.md).

Run with: uvicorn splitter.app:create_app --factory
          (needs RAW_BUCKET, WORK_BUCKET, TASKS_TOPIC and FIRESTORE_DATABASE).
"""

import logging
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request, Response

from adapters.env import required_env
from adapters.jobs import FirestoreJobStore, JobStore
from adapters.pubsub import Publisher, PubSubPublisher
from adapters.store import GcsStore, ObjectMissing, ObjectStore
from contracts.job import NOT_VIDEO, SOURCE_MISSING, JobError
from contracts.manifest import Manifest
from contracts.messages import TranscodeTask
from contracts.paths import job_from_source_key, manifest_key, segment_key, source_key, tasks_published_key
from contracts.presets import RENDITIONS
from contracts.status import JobStatus
from splitter.split import split_source

log = logging.getLogger("splitter")


def create_app(
    raw: ObjectStore | None = None,
    work: ObjectStore | None = None,
    publisher: Publisher | None = None,
    tasks_topic: str | None = None,
    jobs: JobStore | None = None,
) -> FastAPI:
    """Build the app. Arguments left out come from RAW_BUCKET, WORK_BUCKET, TASKS_TOPIC, FIRESTORE_DATABASE and Pub/Sub."""
    raw = raw or GcsStore(required_env("RAW_BUCKET"))
    work = work or GcsStore(required_env("WORK_BUCKET"))
    publisher = publisher or PubSubPublisher()
    tasks_topic = tasks_topic or required_env("TASKS_TOPIC")
    jobs = jobs or FirestoreJobStore(required_env("FIRESTORE_DATABASE"))
    app = FastAPI()

    @app.post("/upload")
    async def handle_upload(request: Request) -> Response:
        job_id = _job_from_event(await request.json())
        if job_id is None:
            return Response(status_code=200)
        if jobs.get(job_id) is None:
            log.info("no job %s; uploads must start at the API", job_id)
            return Response(status_code=200)
        if work.exists(tasks_published_key(job_id)):
            log.info("job %s already split; skipping repeated event", job_id)
            return Response(status_code=200)
        jobs.advance(job_id, JobStatus.SPLITTING)
        return _split_and_publish(raw, work, publisher, tasks_topic, jobs, job_id)

    return app


def _job_from_event(body: object) -> str | None:
    name = body.get("name") if isinstance(body, dict) else None
    job_id = job_from_source_key(name) if isinstance(name, str) else None
    if job_id is None:
        log.info("ignoring object %r", name)
    return job_id


def _split_and_publish(
    raw: ObjectStore, work: ObjectStore, publisher: Publisher, topic: str, jobs: JobStore, job_id: str
) -> Response:
    """Split the source, write the manifest, set the task total, publish every task, write the marker: in that order."""
    with tempfile.TemporaryDirectory() as tmp:
        segments = _split(raw, job_id, Path(tmp))
        if isinstance(segments, JobError):
            jobs.advance(job_id, JobStatus.FAILED, error=segments)
            return Response(status_code=200)  # a retry can't fix it
        for index, segment in enumerate(segments):
            work.upload(segment, segment_key(job_id, index))
    manifest = Manifest(segments=len(segments), renditions=tuple(r.name for r in RENDITIONS))
    work.write_text(manifest_key(job_id), manifest.to_json())
    jobs.advance(job_id, JobStatus.TRANSCODING, tasks_total=manifest.task_count)
    for rendition in manifest.renditions:
        for index in range(manifest.segments):
            publisher.publish(topic, TranscodeTask(job_id, rendition, index).to_json())
    work.write_text(tasks_published_key(job_id), "")
    log.info("job %s: %d segments, %d tasks published", job_id, manifest.segments, manifest.task_count)
    return Response(status_code=204)


def _split(raw: ObjectStore, job_id: str, tmp: Path) -> list[Path] | JobError:
    """Download and split the source. Return the job's error instead if it's gone or ffmpeg can't split it."""
    source = tmp / "source.mp4"
    try:
        raw.download(source_key(job_id), source)
        return split_source(source, tmp / "segments")
    except ObjectMissing:
        log.error("job %s: source is gone", job_id)
        return JobError(SOURCE_MISSING, "the uploaded source no longer exists")
    except subprocess.CalledProcessError as exc:
        log.error("job %s: source is not a splittable video: %s", job_id, exc)
        return JobError(NOT_VIDEO, "the upload is not a video ffmpeg can split")
