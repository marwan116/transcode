"""HTTP API for jobs: create one with a signed upload policy, then poll it.

The API writes only AWAITING_UPLOAD. The splitter, worker and finalizer move
the job on (docs/stages/03-jobs.md). Download links are signed per request, so
the ETag hashes the job's state rather than the response body.

Run with: uvicorn api.app:create_app --factory
          (needs FIRESTORE_DATABASE, RAW_BUCKET and WORK_BUCKET).
"""

import hashlib
import json
from datetime import timedelta

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from adapters.env import required_env
from adapters.jobs import FirestoreJobStore, JobStore
from adapters.signing import GcsSigner, Signer
from contracts.job import Job, new_job_id
from contracts.paths import source_key
from contracts.status import JobStatus, percent

UPLOAD_MAX_BYTES = 2 * 1024**3  # 2 GiB
UPLOAD_CONTENT_TYPE_PREFIX = "video/"
UPLOAD_TTL = timedelta(minutes=15)
DOWNLOAD_TTL = timedelta(hours=1)


def create_app(jobs: JobStore | None = None, signer: Signer | None = None) -> FastAPI:
    """Build the app. Arguments left out come from FIRESTORE_DATABASE, RAW_BUCKET and WORK_BUCKET."""
    jobs = jobs or FirestoreJobStore(required_env("FIRESTORE_DATABASE"))
    signer = signer or GcsSigner(required_env("RAW_BUCKET"), required_env("WORK_BUCKET"))
    app = FastAPI()

    @app.post("/v1/jobs", status_code=201)
    def create_job(response: Response) -> dict:
        job_id = new_job_id()
        policy = signer.upload_policy(  # signed first, so a signing failure leaves no job behind
            source_key(job_id),
            max_bytes=UPLOAD_MAX_BYTES,
            content_type_prefix=UPLOAD_CONTENT_TYPE_PREFIX,
            ttl=UPLOAD_TTL,
        )
        job = jobs.create(job_id)
        response.headers["Location"] = f"/v1/jobs/{job_id}"
        return {
            "job_id": job_id,
            "status": job.status,
            "upload": {"url": policy.url, "fields": policy.fields, "expires_at": policy.expires_at.isoformat()},
        }

    @app.get("/v1/jobs/{job_id}")
    def read_job(job_id: str, request: Request) -> Response:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        etag = _etag(job)
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        return JSONResponse(_view(job, signer), headers={"ETag": etag})

    return app


def _view(job: Job, signer: Signer) -> dict:
    done = job.status == JobStatus.DONE
    return {
        "job_id": job.job_id,
        "status": job.status,
        "progress": {
            "tasks_done": job.tasks_done,
            "tasks_total": job.tasks_total,
            "percent": 100 if done else percent(job.tasks_done, job.tasks_total),
        },
        "outputs": {r: signer.download_url(key, ttl=DOWNLOAD_TTL) for r, key in job.outputs.items()} if done else {},
        "error": None if job.error is None else {"code": job.error.code, "message": job.error.message},
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }


def _etag(job: Job) -> str:
    state = json.dumps(job.to_dict(), sort_keys=True, default=str)
    return '"' + hashlib.sha256(state.encode()).hexdigest()[:32] + '"'
