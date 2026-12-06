"""Pub/Sub message bodies exchanged between services.

Bodies are UTF-8 JSON with sorted keys. Renaming a field breaks consumers,
so change libs/contracts/SPEC.md first.
"""

import json
from dataclasses import asdict, dataclass
from typing import Any, Self


def _encode(body: Any) -> str:
    return json.dumps(asdict(body), sort_keys=True)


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
        return cls(**json.loads(raw))


@dataclass(frozen=True)
class FinalizeJob:
    job_id: str

    def to_json(self) -> str:
        return _encode(self)

    @classmethod
    def from_json(cls, raw: str) -> Self:
        return cls(**json.loads(raw))
