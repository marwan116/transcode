"""HTTP entry point for Pub/Sub push deliveries of FinalizeJob: join each rendition into one MP4.

FinalizeJob can arrive more than once (see docs/stages/02-pipeline.md), so a
job whose done.json exists is acked without joining again. done.json is
written after every MP4, and the job's DONE status after done.json, so a repeat
after a crash between the two still finishes the job. A missing segment or a
failed join returns 500 for retry.

Run with: uvicorn finalizer.app:create_app --factory   (needs WORK_BUCKET and FIRESTORE_DATABASE).
"""

import json
import logging
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request, Response

from adapters.env import required_env
from adapters.jobs import FirestoreJobStore, JobStore
from adapters.pubsub import BadPush, decode_push
from adapters.store import GcsStore, ObjectMissing, ObjectStore
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob
from contracts.paths import done_key, final_key, manifest_key, rendition_segment_key
from contracts.status import JobStatus
from finalizer.concat import concat_segments

log = logging.getLogger("finalizer")


def create_app(store: ObjectStore | None = None, jobs: JobStore | None = None) -> FastAPI:
    """Build the app. Arguments left out come from WORK_BUCKET and FIRESTORE_DATABASE."""
    store = store or GcsStore(required_env("WORK_BUCKET"))
    jobs = jobs or FirestoreJobStore(required_env("FIRESTORE_DATABASE"))
    app = FastAPI()

    @app.post("/finalize")
    async def handle_finalize(request: Request) -> Response:
        job_id = _decode_job(await request.json())
        if job_id is None:
            return Response(status_code=200)  # acked and dropped: retrying cannot fix a bad body
        if jobs.get(job_id) is None:
            log.error("no job %s; acking", job_id)
            return Response(status_code=200)
        if store.exists(done_key(job_id)):
            log.info("job %s already finalized; skipping repeated message", job_id)
            outputs = json.loads(store.read_text(done_key(job_id)))["outputs"]
            _mark_done(jobs, job_id, outputs)
            return Response(status_code=200)
        jobs.advance(job_id, JobStatus.FINALIZING)
        return _finalize(store, jobs, job_id)

    return app


def _decode_job(envelope: object) -> str | None:
    try:
        return FinalizeJob.from_json(decode_push(envelope)).job_id
    except (BadPush, KeyError, TypeError, ValueError) as exc:
        log.warning("dropping malformed FinalizeJob: %s", exc)
        return None


def _finalize(store: ObjectStore, jobs: JobStore, job_id: str) -> Response:
    try:
        manifest = Manifest.from_json(store.read_text(manifest_key(job_id)))
    except ObjectMissing:
        log.error("job %s has no manifest; acking", job_id)
        return Response(status_code=200)
    outputs = {}
    for rendition in manifest.renditions:
        try:
            outputs[rendition] = _join_rendition(store, job_id, rendition, manifest.segments)
        except ObjectMissing as exc:
            log.error("job %s: segment %s missing; retrying", job_id, exc)
            return Response(status_code=500)
        except subprocess.CalledProcessError as exc:
            log.error("job %s: joining %s failed: %s", job_id, rendition, exc)
            return Response(status_code=500)
    store.write_text(done_key(job_id), json.dumps({"outputs": outputs}, sort_keys=True))
    _mark_done(jobs, job_id, outputs)
    log.info("job %s finalized: %s", job_id, ", ".join(outputs))
    return Response(status_code=204)


def _mark_done(jobs: JobStore, job_id: str, outputs: dict[str, str]) -> None:
    """Move the job to DONE with its outputs. From TRANSCODING, pass through FINALIZING first."""
    jobs.advance(job_id, JobStatus.FINALIZING)
    jobs.advance(job_id, JobStatus.DONE, outputs=outputs)


def _join_rendition(store: ObjectStore, job_id: str, rendition: str, segments: int) -> str:
    """Download one rendition's segments, join them, upload the MP4 and return its key.

    One rendition at a time, in its own temp directory, so disk use stays at one rendition.
    """
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for index in range(segments):
            part = Path(tmp) / f"{index:05d}.ts"
            store.download(rendition_segment_key(job_id, rendition, index), part)
            parts.append(part)
        joined = concat_segments(parts, Path(tmp) / f"{rendition}.mp4")
        key = final_key(job_id, rendition)
        store.upload(joined, key)
    return key
