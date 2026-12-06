"""Job manifest: what the splitter produced, which the worker's fan-in check and the finalizer read.

Stored as JSON with sorted keys at contracts.paths.manifest_key(job).
"""

import json
from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True)
class Manifest:
    segments: int
    renditions: tuple[str, ...]

    @property
    def task_count(self) -> int:
        """Tasks in the job: one per (rendition, segment)."""
        return self.segments * len(self.renditions)

    def to_json(self) -> str:
        return json.dumps({"renditions": list(self.renditions), "segments": self.segments}, sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> Self:
        body = json.loads(raw)
        return cls(segments=int(body["segments"]), renditions=tuple(body["renditions"]))
