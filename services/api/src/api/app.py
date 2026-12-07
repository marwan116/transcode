"""HTTP API for jobs: create one with a signed upload policy, read it, list yours.

Every request comes through API Gateway, which checks the caller's ID token and
passes its claims in X-Apigateway-Api-Userinfo. Only the gateway may invoke this
service, so the header is trusted; a request without it is 401. A job belongs to
the user who created it, and anyone else gets the same 404 as for a missing job.

The API writes only AWAITING_UPLOAD. The splitter, worker and finalizer move
the job on. Download links are signed per request, so the ETag hashes the job's
state rather than the response body.

Run with: uvicorn api.app:create_app --factory
          (needs FIRESTORE_DATABASE, RAW_BUCKET and WORK_BUCKET; UI_ORIGIN enables CORS).
"""

import base64
import binascii
import hashlib
import json
import os
from datetime import timedelta

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from adapters.env import required_env
from adapters.jobs import FirestoreJobStore, JobStore, LimitExceeded
from adapters.signing import GcsSigner, Signer
from contracts.job import Job, new_job_id
from contracts.limits import Limits
from contracts.paths import source_key
from contracts.status import JobStatus, percent

UPLOAD_MAX_BYTES = 2 * 1024**3  # 2 GiB
UPLOAD_CONTENT_TYPE_PREFIX = "video/"
UPLOAD_TTL = timedelta(minutes=15)
DOWNLOAD_TTL = timedelta(hours=1)
LIMITS = Limits(upload_window=UPLOAD_TTL)
USERINFO_HEADER = "X-Apigateway-Api-Userinfo"


def create_app(jobs: JobStore | None = None, signer: Signer | None = None, ui_origin: str | None = None) -> FastAPI:
    """Build the app. Arguments left out come from FIRESTORE_DATABASE, RAW_BUCKET, WORK_BUCKET and UI_ORIGIN."""
    jobs = jobs or FirestoreJobStore(required_env("FIRESTORE_DATABASE"))
    signer = signer or GcsSigner(required_env("RAW_BUCKET"), required_env("WORK_BUCKET"))
    ui_origin = ui_origin or os.environ.get("UI_ORIGIN")
    app = FastAPI()
    if ui_origin:
        _allow_browser_calls_from(app, ui_origin)

    def owned(job_id: str, user: str) -> Job:
        job = jobs.get(job_id)
        if job is None or job.owner != user:
            raise HTTPException(status_code=404, detail="job not found")
        return job

    @app.post("/v1/jobs", status_code=201, response_model=None)
    def create_job(response: Response, userinfo: str | None = Header(None, alias=USERINFO_HEADER)) -> dict | Response:
        user = _user(userinfo)
        job_id = new_job_id()
        policy = signer.upload_policy(  # signed first, so a signing failure leaves no job behind
            source_key(job_id),
            max_bytes=UPLOAD_MAX_BYTES,
            content_type_prefix=UPLOAD_CONTENT_TYPE_PREFIX,
            ttl=UPLOAD_TTL,
        )
        try:
            job = jobs.create(job_id, user, limits=LIMITS)
        except LimitExceeded as refused:
            return _too_many(refused)
        response.headers["Location"] = f"/v1/jobs/{job_id}"
        return {
            "job_id": job_id,
            "status": job.status,
            "upload": {"url": policy.url, "fields": policy.fields, "expires_at": policy.expires_at.isoformat()},
        }

    @app.get("/v1/jobs")
    def list_jobs(userinfo: str | None = Header(None, alias=USERINFO_HEADER)) -> dict:
        return {"jobs": [_summary(job) for job in jobs.list_for(_user(userinfo))]}

    @app.get("/v1/jobs/{job_id}")
    def read_job(job_id: str, request: Request, userinfo: str | None = Header(None, alias=USERINFO_HEADER)) -> Response:
        job = owned(job_id, _user(userinfo))
        etag = _etag(job)
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        return JSONResponse(_view(job, signer), headers={"ETag": etag})

    return app


def _allow_browser_calls_from(app: FastAPI, origin: str) -> None:
    """CORS for the UI only. Preflights carry no token; the gateway passes them through."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "If-None-Match"],
        expose_headers=["ETag", "Retry-After", "Location"],
        max_age=3600,
    )


def _user(userinfo: str | None) -> str:
    """The signed-in user's ID from the gateway's userinfo header (base64url JSON claims); 401 if absent."""
    if not userinfo:
        raise HTTPException(status_code=401, detail="sign in first")
    try:
        claims = json.loads(base64.urlsafe_b64decode(userinfo + "=" * (-len(userinfo) % 4)))
        user = claims["sub"]
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise HTTPException(status_code=401, detail="sign in first") from None
    if not isinstance(user, str) or not user:
        raise HTTPException(status_code=401, detail="sign in first")
    return user


def _too_many(refused: LimitExceeded) -> JSONResponse:
    """429 with the refusal's code and message at the top level, and Retry-After when it's known."""
    refusal = refused.refusal
    headers = {} if refusal.retry_after is None else {"Retry-After": str(refusal.retry_after)}
    return JSONResponse({"code": refusal.code, "message": refusal.message}, status_code=429, headers=headers)


def _summary(job: Job) -> dict:
    """A job without its download links: what the list shows."""
    done = job.status == JobStatus.DONE
    return {
        "job_id": job.job_id,
        "status": job.status,
        "progress": {
            "tasks_done": job.tasks_done,
            "tasks_total": job.tasks_total,
            "percent": 100 if done else percent(job.tasks_done, job.tasks_total),
        },
        "error": None if job.error is None else {"code": job.error.code, "message": job.error.message},
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }


def _view(job: Job, signer: Signer) -> dict:
    """A single job, with a signed download link per rendition once it's DONE."""
    done = job.status == JobStatus.DONE
    links = {r: signer.download_url(key, ttl=DOWNLOAD_TTL) for r, key in job.outputs.items()} if done else {}
    return {**_summary(job), "outputs": links}


def _etag(job: Job) -> str:
    state = json.dumps(job.to_dict(), sort_keys=True, default=str)
    return '"' + hashlib.sha256(state.encode()).hexdigest()[:32] + '"'
