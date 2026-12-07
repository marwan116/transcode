"""Stage 3 cloud eval: a job created through the API reaches DONE, and its upload policy holds.

Needs a deployed stack. Create and upload with `make upload`, then run `make verify JOB=…`,
which sets TRANSCODE_API_URL and TRANSCODE_JOB_ID. Calls carry your gcloud identity token.
"""

import os
import time

import httpx
import pytest

from api_client import ApiClient, upload_with_policy
from contracts.presets import RENDITIONS, by_name
from evals.probe import probe

API_URL = os.environ.get("TRANSCODE_API_URL", "")
JOB = os.environ.get("TRANSCODE_JOB_ID", "")
TIMEOUT_S = 900  # same budget as the Stage 2 cloud eval
POLL_S = 10

pytestmark = [
    pytest.mark.cloud,
    pytest.mark.skipif(not (API_URL and JOB), reason="set TRANSCODE_API_URL and TRANSCODE_JOB_ID"),
]


@pytest.fixture(scope="module")
def api() -> ApiClient:
    return ApiClient(API_URL)


def wait_until_finished(api: ApiClient, job_id: str) -> dict:
    """Poll the API until the job is DONE or FAILED; fail at the timeout."""
    deadline = time.monotonic() + TIMEOUT_S
    while (job := api.get_job(job_id))["status"] not in ("DONE", "FAILED"):
        if time.monotonic() > deadline:
            pytest.fail(f"job {job_id} still {job['status']} after {TIMEOUT_S} s")
        time.sleep(POLL_S)
    return job


def test_job_reaches_done_with_full_progress(api):
    """The API reports DONE, 100%, and every task counted exactly once."""
    job = wait_until_finished(api, JOB)

    assert job["status"] == "DONE", job["error"]
    progress = job["progress"]
    assert progress["percent"] == 100
    assert progress["tasks_total"] > 0
    assert progress["tasks_done"] == progress["tasks_total"]


def test_download_links_serve_each_rendition(api, tmp_path):
    """Each signed link downloads an MP4 at its preset's size, without any Google credentials."""
    outputs = wait_until_finished(api, JOB)["outputs"]

    assert set(outputs) == {r.name for r in RENDITIONS}
    for name, url in outputs.items():
        local = tmp_path / f"{name}.mp4"
        local.write_bytes(httpx.get(url, timeout=120).raise_for_status().content)
        info = probe(local)
        preset = by_name(name)
        assert (info.width, info.height) == (preset.width, preset.height), name


def test_upload_policy_rejects_a_non_video(api, tmp_path):
    """Cloud Storage refuses an upload whose Content-Type isn't video/*, and the job keeps waiting."""
    job = api.create_job()
    notes = tmp_path / "notes.txt"
    notes.write_text("not a video")

    response = upload_with_policy(job["upload"], notes, "text/plain")

    # A violated policy condition is a 400 whose body names the condition.
    assert response.status_code == 400
    assert "InvalidPolicyDocument" in response.text
    assert "$Content-Type" in response.text
    assert api.get_job(job["job_id"])["status"] == "AWAITING_UPLOAD"
