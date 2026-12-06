"""Pub/Sub push request bodies, as Cloud Run receives them, for the service evals."""

import base64


def push_envelope(data: bytes) -> dict:
    """Wrap raw bytes the way Pub/Sub's push endpoint does."""
    return {"message": {"data": base64.b64encode(data).decode(), "messageId": "m1"}, "subscription": "s"}


def message_envelope(message) -> dict:
    """Wrap a contracts message (anything with to_json) in a push envelope."""
    return push_envelope(message.to_json().encode())
