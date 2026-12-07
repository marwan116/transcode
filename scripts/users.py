"""Test users: an Identity Platform ID token for any user ID, with no browser.

The transcode-evals service account signs a Firebase custom token for the user
through the IAM signJwt API, using your gcloud credentials (Terraform lets the
person who applies the stack sign as it). Identity Platform trades the custom
token for an ID token, which API Gateway accepts like any signed-in user's.
"""

import json
import secrets
import subprocess
import time

import httpx

TOKEN_AUDIENCE = "https://identitytoolkit.googleapis.com/google.identity.identitytoolkit.v1.IdentityToolkit"
SIGN_JWT = "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{email}:signJwt"
SIGN_IN = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"
TIMEOUT_S = 30


def new_uid() -> str:
    """A user ID no earlier run has used: eval- and 12 hex characters."""
    return f"eval-{secrets.token_hex(6)}"


def id_token(uid: str, *, api_key: str, signer_email: str) -> str:
    """An ID token for uid, valid for an hour."""
    custom = _custom_token(uid, signer_email)
    response = httpx.post(SIGN_IN, params={"key": api_key}, json={"token": custom, "returnSecureToken": True}, timeout=TIMEOUT_S)
    response.raise_for_status()
    return response.json()["idToken"]


def _custom_token(uid: str, signer_email: str) -> str:
    now = int(time.time())
    claims = {"iss": signer_email, "sub": signer_email, "aud": TOKEN_AUDIENCE, "iat": now, "exp": now + 3600, "uid": uid}
    response = httpx.post(
        SIGN_JWT.format(email=signer_email),
        headers={"Authorization": f"Bearer {_access_token()}"},
        json={"payload": json.dumps(claims)},
        timeout=TIMEOUT_S,
    )
    response.raise_for_status()
    return response.json()["signedJwt"]


def _access_token() -> str:
    """Your gcloud access token, for the IAM call."""
    return subprocess.run(
        ["gcloud", "auth", "print-access-token"], check=True, capture_output=True, text=True
    ).stdout.strip()
