"""A small client for the job API, used by make upload and the cloud evals.

The API is private, so every call carries your identity token from
`gcloud auth print-identity-token`. Uploads go straight to Cloud Storage with
the policy the API signed; no video bytes pass through the API.
"""

import subprocess
from pathlib import Path

import httpx

TIMEOUT_S = 60
UPLOAD_TIMEOUT_S = 600  # a 2 GiB upload on a slow link


def identity_token() -> str:
    """Your gcloud identity token. Cloud Run accepts it for the project Owner."""
    return subprocess.run(
        ["gcloud", "auth", "print-identity-token"], check=True, capture_output=True, text=True
    ).stdout.strip()


class ApiClient:
    def __init__(self, api_url: str, token: str | None = None):
        self._http = httpx.Client(
            base_url=api_url,
            headers={"Authorization": f"Bearer {token or identity_token()}"},
            timeout=TIMEOUT_S,
        )

    def create_job(self) -> dict:
        """POST /v1/jobs: the new job's ID, status and upload policy."""
        response = self._http.post("/v1/jobs")
        response.raise_for_status()
        return response.json()

    def get_job(self, job_id: str) -> dict:
        response = self._http.get(f"/v1/jobs/{job_id}")
        response.raise_for_status()
        return response.json()


def upload_with_policy(upload: dict, path: Path, content_type: str) -> httpx.Response:
    """Post the file to Cloud Storage with a signed policy: every policy field, then Content-Type, then the file."""
    data = {**upload["fields"], "Content-Type": content_type}
    with path.open("rb") as f:
        return httpx.post(upload["url"], data=data, files={"file": (path.name, f, content_type)}, timeout=UPLOAD_TIMEOUT_S)
