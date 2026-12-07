"""Job API: create a job with a signed upload policy, read its status, progress and links,
and list your jobs. Every call is made as a signed-in user, whose identity API Gateway
passes in X-Apigateway-Api-Userinfo.
"""

import base64
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from adapters.jobs import MemoryJobStore
from adapters.signing import FakeSigner
from api.app import create_app
from contracts.job import JobError
from contracts.paths import final_key, source_key
from contracts.status import JobStatus

TASKS = 9  # one 3-segment source × three renditions
GIB = 1024**3
ALICE, BOB = "u-alice", "u-bob"
UI_ORIGIN = "https://transcode-ui.example.run.app"
USERINFO = "X-Apigateway-Api-Userinfo"


def userinfo(uid: str) -> dict[str, str]:
    """The header API Gateway adds after checking a Firebase ID token: its claims, base64url without padding."""
    claims = {"sub": uid, "user_id": uid, "iss": "https://securetoken.google.com/p", "aud": "p"}
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return {USERINFO: encoded}


@pytest.fixture
def jobs():
    return MemoryJobStore()


@pytest.fixture
def signer():
    return FakeSigner()


@pytest.fixture
def app(jobs, signer):
    return create_app(jobs, signer, ui_origin=UI_ORIGIN)


@pytest.fixture
def client(app):
    """Calls as Alice, the way every request arrives through the gateway."""
    return TestClient(app, headers=userinfo(ALICE))


@pytest.fixture
def bob(app):
    return TestClient(app, headers=userinfo(BOB))


@pytest.fixture
def anonymous(app):
    """A call with no user header: one that didn't come through the gateway."""
    return TestClient(app)


def create_job(client: TestClient) -> str:
    return client.post("/v1/jobs").json()["job_id"]


def run_to(jobs: MemoryJobStore, job_id: str, status: JobStatus, tasks_done: int = 0) -> None:
    """
    Move a job along the forward path as the services would, recording tasks_done tasks.

        AWAITING_UPLOAD → SPLITTING → TRANSCODING (tasks_total=9) → FINALIZING → DONE
    """
    jobs.advance(job_id, JobStatus.SPLITTING)
    jobs.advance(job_id, JobStatus.TRANSCODING, tasks_total=TASKS)
    for index in range(tasks_done):
        jobs.record_task(job_id, f"480p-{index:05d}")
    if status in (JobStatus.FINALIZING, JobStatus.DONE):
        jobs.advance(job_id, JobStatus.FINALIZING)
    if status == JobStatus.DONE:
        jobs.advance(job_id, JobStatus.DONE, outputs={"480p": final_key(job_id, "480p")})


def test_create_returns_a_new_job_awaiting_upload(client, jobs):
    """POST creates the job document and returns 201, its ID and where to read it."""
    response = client.post("/v1/jobs")

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "AWAITING_UPLOAD"
    assert response.headers["location"] == f"/v1/jobs/{body['job_id']}"
    assert jobs.get(body["job_id"]).status == JobStatus.AWAITING_UPLOAD


def test_each_create_makes_a_different_job(client):
    assert create_job(client) != create_job(client)


def test_upload_policy_is_for_this_jobs_source_only(client, signer):
    """The policy is signed for exactly {job}/source.mp4, video content, 1 byte to 2 GiB, for 15 minutes."""
    body = client.post("/v1/jobs").json()

    assert body["upload"]["fields"]["key"] == source_key(body["job_id"])
    (request,) = signer.policies
    assert request.key == source_key(body["job_id"])
    assert request.max_bytes == 2 * GIB
    assert request.content_type_prefix == "video/"
    assert request.ttl == timedelta(minutes=15)


def test_unknown_job_is_404(client):
    assert client.get("/v1/jobs/j-nope").status_code == 404


def test_read_reports_status_and_progress(client, jobs):
    """Mid-transcode, progress is the floor of done over total, and there are no links yet."""
    job_id = create_job(client)
    run_to(jobs, job_id, JobStatus.TRANSCODING, tasks_done=4)

    body = client.get(f"/v1/jobs/{job_id}").json()

    assert body["status"] == "TRANSCODING"
    assert body["progress"] == {"tasks_done": 4, "tasks_total": TASKS, "percent": 44}
    assert body["outputs"] == {}
    assert body["error"] is None


def test_percent_stays_below_100_until_done(client, jobs):
    """Every task counted but the MP4s not joined yet: the job shows 99%, not 100%."""
    job_id = create_job(client)
    run_to(jobs, job_id, JobStatus.FINALIZING, tasks_done=TASKS)

    body = client.get(f"/v1/jobs/{job_id}").json()

    assert body["progress"]["percent"] == 99


def test_done_job_has_100_percent_and_signed_links(client, jobs, signer):
    """A DONE job shows 100% and one download link per rendition, signed for an hour."""
    job_id = create_job(client)
    run_to(jobs, job_id, JobStatus.DONE, tasks_done=TASKS)

    body = client.get(f"/v1/jobs/{job_id}").json()

    assert body["progress"]["percent"] == 100
    assert body["outputs"] == {"480p": signer.download_url(final_key(job_id, "480p"), ttl=timedelta(hours=1))}


def test_failed_job_reports_its_error(client, jobs):
    """A FAILED job carries the error code and message the splitter wrote."""
    job_id = create_job(client)
    jobs.advance(job_id, JobStatus.FAILED, error=JobError("not_video", "not a video"))

    body = client.get(f"/v1/jobs/{job_id}").json()

    assert body["status"] == "FAILED"
    assert body["error"] == {"code": "not_video", "message": "not a video"}


def test_unchanged_job_returns_304(client, jobs):
    """A poll with the last ETag gets 304 until the job changes, then the new state."""
    job_id = create_job(client)
    first = client.get(f"/v1/jobs/{job_id}")
    etag = first.headers["etag"]

    unchanged = client.get(f"/v1/jobs/{job_id}", headers={"If-None-Match": etag})
    run_to(jobs, job_id, JobStatus.TRANSCODING, tasks_done=1)
    changed = client.get(f"/v1/jobs/{job_id}", headers={"If-None-Match": etag})

    assert unchanged.status_code == 304
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag


# ---------------------------------------------------------------- Stage 4: who's calling, whose job, limits


def test_call_without_a_user_is_401(anonymous):
    """No gateway user header means the caller wasn't signed in: every endpoint refuses."""
    assert anonymous.post("/v1/jobs").status_code == 401
    assert anonymous.get("/v1/jobs").status_code == 401
    assert anonymous.get("/v1/jobs/j-any").status_code == 401


def test_unreadable_user_header_is_401(app):
    garbled = TestClient(app, headers={USERINFO: "not base64 json"})

    assert garbled.post("/v1/jobs").status_code == 401


def test_job_belongs_to_its_creator(client, jobs):
    job_id = create_job(client)

    assert jobs.get(job_id).owner == ALICE


def test_someone_elses_job_is_404(client, bob):
    """Bob can't read Alice's job, and can't tell it exists: same answer as a missing job."""
    job_id = create_job(client)

    response = bob.get(f"/v1/jobs/{job_id}")

    assert response.status_code == 404
    assert response.json() == bob.get("/v1/jobs/j-nope").json()


def test_list_shows_your_jobs_newest_first(client, bob):
    """Each person's list holds only their jobs, newest first, with status and progress."""
    first, second = create_job(client), create_job(client)
    create_job(bob)

    listed = client.get("/v1/jobs").json()["jobs"]

    assert [j["job_id"] for j in listed] == [second, first]
    assert listed[0]["status"] == "AWAITING_UPLOAD"
    assert listed[0]["progress"]["percent"] == 0


def test_create_past_the_limit_is_429_with_retry_after(client, jobs):
    """The sixth job in an hour is refused with its code and a Retry-After in seconds."""
    for _ in range(5):
        job_id = create_job(client)
        jobs.advance(job_id, JobStatus.FAILED, error=JobError("not_video", "test"))  # not active

    response = client.post("/v1/jobs")

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_jobs"
    assert int(response.headers["retry-after"]) > 0


def test_third_active_job_is_429(client):
    """Two jobs waiting for their uploads are active, so a third is refused, with no Retry-After."""
    create_job(client)
    create_job(client)

    response = client.post("/v1/jobs")

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_active_jobs"
    assert "retry-after" not in response.headers


def test_preflight_from_the_ui_is_allowed(anonymous):
    """The browser's CORS preflight carries no token, and the API answers it for the UI's origin only."""
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"}

    ours = anonymous.options("/v1/jobs", headers={"Origin": UI_ORIGIN, **preflight})
    theirs = anonymous.options("/v1/jobs", headers={"Origin": "https://evil.example", **preflight})

    assert ours.status_code == 200
    assert ours.headers["access-control-allow-origin"] == UI_ORIGIN
    assert "access-control-allow-origin" not in theirs.headers


def test_ui_can_read_etag_and_retry_after(client):
    """Cross-origin JavaScript sees only exposed headers; the UI needs ETag, Retry-After and Location."""
    response = client.get("/v1/jobs", headers={"Origin": UI_ORIGIN})

    exposed = {h.strip().lower() for h in response.headers["access-control-expose-headers"].split(",")}
    assert {"etag", "retry-after", "location"} <= exposed
