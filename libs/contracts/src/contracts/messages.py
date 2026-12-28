"""Pub/Sub message bodies exchanged between services.

Bodies are UTF-8 JSON with sorted keys. Renaming a field breaks consumers,
so change libs/contracts/SPEC.md first.

Readers ignore fields they don't know. During a rollout an older revision reads
what a newer one writes, so a new optional field must not break it
(docs/stages/05-delivery/cd.md, contract compatibility).
"""

import json
from dataclasses import asdict, dataclass, fields
from typing import Any, Self


def _encode(body: Any) -> str:
    return json.dumps(asdict(body), sort_keys=True)


def _decode(cls: type, raw: str) -> dict[str, Any]:
    """The body's fields that cls declares; unknown fields are dropped."""
    known = {f.name for f in fields(cls)}
    return {k: v for k, v in json.loads(raw).items() if k in known}


@dataclass(frozen=True)
class TranscodeTask:
    job_id: str
    rendition: str
    segment_index: int

    @property
    def task_id(self) -> str:
        """Stable across redeliveries: the worker records each task once under this ID."""
        return f"{self.rendition}-{self.segment_index:05d}"

    def to_json(self) -> str:
        return _encode(self)

    @classmethod
    def from_json(cls, raw: str) -> Self:
        return cls(**_decode(cls, raw))


@dataclass(frozen=True)
class FinalizeJob:
    job_id: str

    def to_json(self) -> str:
        return _encode(self)

    @classmethod
    def from_json(cls, raw: str) -> Self:
        return cls(**_decode(cls, raw))
