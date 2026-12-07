"""A small client for the job API, used by make upload and the cloud evals.

Calls go through API Gateway with a signed-in user's ID token (scripts/users.py
makes them for test users). Uploads go straight to Cloud Storage with the policy
the API signed; no video bytes pass through the gateway or the API.
"""

from pathlib import Path

import httpx

TIMEOUT_S = 60
UPLOAD_TIMEOUT_S = 600  # a 2 GiB upload on a slow link


class ApiClient:
    def __init__(self, gateway_url: str, id_token: str):
        self._http = httpx.Client(
            base_url=gateway_url,
            headers={"Authorization": f"Bearer {id_token}"},
            timeout=TIMEOUT_S,
        )

    def request(self, method: str, path: str) -> httpx.Response:
        """A raw call, for checking status codes."""
        return self._http.request(method, path)

    def create_job(self) -> dict:
        """POST /v1/jobs: the new job's ID, status and upload policy."""
        return self.request("POST", "/v1/jobs").raise_for_status().json()

    def get_job(self, job_id: str) -> dict:
        return self.request("GET", f"/v1/jobs/{job_id}").raise_for_status().json()

    def list_jobs(self) -> list[dict]:
        """GET /v1/jobs: your jobs, newest first."""
        return self.request("GET", "/v1/jobs").raise_for_status().json()["jobs"]


def upload_with_policy(upload: dict, path: Path, content_type: str) -> httpx.Response:
    """Post the file to Cloud Storage with a signed policy: every policy field, then Content-Type, then the file."""
    data = {**upload["fields"], "Content-Type": content_type}
    with path.open("rb") as f:
        return httpx.post(upload["url"], data=data, files={"file": (path.name, f, content_type)}, timeout=UPLOAD_TIMEOUT_S)
