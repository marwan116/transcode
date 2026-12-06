"""Pub/Sub on both ends: decode a push request, and publish a message.

Push bodies carry the message as base64 under message.data. A publish blocks
until Pub/Sub confirms it and raises if it does not, so callers can return 500.
"""

import base64
import binascii
from typing import Protocol


class BadPush(ValueError):
    """The request body is not a Pub/Sub push envelope with base64 data."""


def decode_push(envelope: object) -> str:
    """Return the message data of a push envelope as text, or raise BadPush."""
    try:
        data = envelope["message"]["data"]  # type: ignore[index]
        return base64.b64decode(data, validate=True).decode()
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise BadPush(str(exc)) from exc


class Publisher(Protocol):
    def publish(self, topic: str, data: str) -> None: ...


class MemoryPublisher:
    """Records each publish as (topic, data). Used by the evals."""

    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def publish(self, topic: str, data: str) -> None:
        self.messages.append((topic, data))


class PubSubPublisher:
    """Publishes to Pub/Sub. topic is the full path, projects/{project}/topics/{name}."""

    TIMEOUT_S = 60

    def __init__(self) -> None:
        from google.cloud import pubsub_v1

        self._client = pubsub_v1.PublisherClient()

    def publish(self, topic: str, data: str) -> None:
        self._client.publish(topic, data.encode()).result(timeout=self.TIMEOUT_S)
