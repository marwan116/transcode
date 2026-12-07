"""Stage 4 cloud eval: the gateway admits only signed-in users, and each user sees only their own jobs.

Needs a deployed stack. make upload creates a job as a fresh test user and prints
its ID and owner; make verify JOB=… OWNER=… sets TRANSCODE_JOB_ID and
TRANSCODE_JOB_OWNER, plus the gateway, UI and test-user settings.
"""

import os

import httpx
import pytest

from evals.cloud_users import CONFIGURED, GATEWAY_URL, client_for, fresh_client

UI_URL = os.environ.get("TRANSCODE_UI_URL", "")
JOB = os.environ.get("TRANSCODE_JOB_ID", "")
OWNER = os.environ.get("TRANSCODE_JOB_OWNER", "")

pytestmark = [
    pytest.mark.cloud,
    pytest.mark.skipif(not (CONFIGURED and UI_URL and JOB and OWNER), reason="run through make verify JOB=… OWNER=…"),
]


def test_gateway_refuses_calls_without_a_token():
    """No Authorization header: the gateway answers 401 and the API never sees the call."""
    assert httpx.get(f"{GATEWAY_URL}/v1/jobs", timeout=30).status_code == 401


def test_gateway_refuses_a_forged_token():
    forged = {"Authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJtZSJ9.c2ln"}

    assert httpx.get(f"{GATEWAY_URL}/v1/jobs", headers=forged, timeout=30).status_code == 401


def test_owner_sees_the_job_in_their_list():
    listed = client_for(OWNER).list_jobs()

    assert JOB in [j["job_id"] for j in listed]


def test_another_user_cannot_see_the_job():
    """A second user gets 404 for the owner's job, and doesn't find it in their own list."""
    stranger = fresh_client()

    assert stranger.request("GET", f"/v1/jobs/{JOB}").status_code == 404
    assert JOB not in [j["job_id"] for j in stranger.list_jobs()]


def test_third_active_job_is_refused():
    """Two jobs waiting for their uploads use up a fresh user's active limit."""
    user = fresh_client()
    user.create_job()
    user.create_job()

    response = user.request("POST", "/v1/jobs")

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_active_jobs"


def test_browser_preflight_from_the_ui_passes_the_gateway():
    """The preflight carries no token; the gateway lets it through and the API allows the UI's origin."""
    headers = {
        "Origin": UI_URL,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization",
    }

    response = httpx.options(f"{GATEWAY_URL}/v1/jobs", headers=headers, timeout=30)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == UI_URL


def test_ui_is_public_and_points_at_the_gateway():
    """Anyone can load the UI, and its config sends the browser to this stack's gateway."""
    page = httpx.get(UI_URL, timeout=30)
    config = httpx.get(f"{UI_URL}/config.js", timeout=30)

    assert page.status_code == 200
    assert GATEWAY_URL in config.text
