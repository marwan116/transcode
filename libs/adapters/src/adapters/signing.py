"""Signed Cloud Storage access: an upload policy for the raw bucket, download URLs for the work bucket.

A signed request acts with the signer's permissions. On Cloud Run there is no
key file, so GcsSigner signs through the IAM signBlob API as the service's own
account, which needs iam.serviceAccountTokenCreator on itself.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol


@dataclass(frozen=True)
class UploadPolicy:
    url: str
    fields: dict[str, str]  # the client posts these, then Content-Type, then the file
    expires_at: datetime


class Signer(Protocol):
    def upload_policy(self, key: str, *, max_bytes: int, content_type_prefix: str, ttl: timedelta) -> UploadPolicy: ...

    def download_url(self, key: str, *, ttl: timedelta) -> str: ...


@dataclass(frozen=True)
class PolicyRequest:
    key: str
    max_bytes: int
    content_type_prefix: str
    ttl: timedelta


class FakeSigner:
    """Records each policy request and returns predictable URLs. Used by the evals."""

    def __init__(self) -> None:
        self.policies: list[PolicyRequest] = []

    def upload_policy(self, key: str, *, max_bytes: int, content_type_prefix: str, ttl: timedelta) -> UploadPolicy:
        self.policies.append(PolicyRequest(key, max_bytes, content_type_prefix, ttl))
        return UploadPolicy("https://storage.example/raw/", {"key": key, "policy": "fake"}, datetime.now(UTC) + ttl)

    def download_url(self, key: str, *, ttl: timedelta) -> str:
        return f"https://storage.example/work/{key}?ttl={int(ttl.total_seconds())}"


class GcsSigner:
    """Signs V4 policies and URLs as the ambient service account, through IAM."""

    def __init__(self, raw_bucket: str, work_bucket: str):
        import google.auth
        import google.auth.transport.requests
        from google.cloud import storage

        self._credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self._auth_request = google.auth.transport.requests.Request()
        self._client = storage.Client(credentials=self._credentials)
        self._raw = raw_bucket
        self._work = work_bucket

    def upload_policy(self, key: str, *, max_bytes: int, content_type_prefix: str, ttl: timedelta) -> UploadPolicy:
        expires_at = datetime.now(UTC) + ttl
        policy = self._client.generate_signed_post_policy_v4(
            bucket_name=self._raw,
            blob_name=key,
            expiration=expires_at,
            conditions=[["content-length-range", 1, max_bytes], ["starts-with", "$Content-Type", content_type_prefix]],
            **self._signing_identity(),
        )
        return UploadPolicy(policy["url"], dict(policy["fields"]), expires_at)

    def download_url(self, key: str, *, ttl: timedelta) -> str:
        blob = self._client.bucket(self._work).blob(key)
        return blob.generate_signed_url(version="v4", expiration=ttl, method="GET", **self._signing_identity())

    def _signing_identity(self) -> dict[str, str]:
        """The account email and a fresh token, so the library signs through IAM instead of a key file."""
        if not self._credentials.valid:
            self._credentials.refresh(self._auth_request)
        return {"service_account_email": self._credentials.service_account_email, "access_token": self._credentials.token}
