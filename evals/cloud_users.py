"""Test users for the cloud evals: API clients that call through the gateway as a given user.

Each user's ID token comes from a custom token signed by the transcode-evals
service account (scripts/users.py), so no browser sign-in is needed.
Settings come from make verify: TRANSCODE_GATEWAY_URL, TRANSCODE_WEB_API_KEY,
TRANSCODE_EVALS_SA.
"""

import os

from api_client import ApiClient
from users import id_token, new_uid

GATEWAY_URL = os.environ.get("TRANSCODE_GATEWAY_URL", "")
WEB_API_KEY = os.environ.get("TRANSCODE_WEB_API_KEY", "")
EVALS_SA = os.environ.get("TRANSCODE_EVALS_SA", "")
CONFIGURED = bool(GATEWAY_URL and WEB_API_KEY and EVALS_SA)


def client_for(uid: str) -> ApiClient:
    """An API client signed in as uid."""
    return ApiClient(GATEWAY_URL, id_token(uid, api_key=WEB_API_KEY, signer_email=EVALS_SA))


def fresh_client() -> ApiClient:
    """An API client for a user no other run has used, so earlier runs can't affect its limits."""
    return client_for(new_uid())
