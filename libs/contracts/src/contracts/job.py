"""The job record: owner, status, progress, outputs and error, as the API reports them.

Services change a job only through adapters.jobs.JobStore, which applies the
status rules in contracts.status. to_dict and from_dict are the stored form.
"""

import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Self

from contracts.status import JobStatus

NOT_VIDEO = "not_video"  # ffmpeg could not split the upload
SOURCE_MISSING = "source_missing"  # the upload event arrived but the object is gone


def new_job_id() -> str:
    """A fresh job ID: j- and 16 hex characters (64 random bits)."""
    return f"j-{secrets.token_hex(8)}"


@dataclass(frozen=True)
class JobError:
    code: str
    message: str


@dataclass(frozen=True)
class Job:
    job_id: str
    status: JobStatus
    created_at: datetime
    updated_at: datetime
    tasks_total: int = 0  # segments × renditions, set by the splitter with TRANSCODING
    tasks_done: int = 0
    outputs: Mapping[str, str] = field(default_factory=dict)  # rendition -> work-bucket key, set with DONE
    error: JobError | None = None
    owner: str = ""  # the signed-in user's ID (Identity Platform uid); empty for jobs made outside the API

    def to_dict(self) -> dict[str, Any]:
        """Every field but job_id, which is the document's name."""
        return {
            "status": str(self.status),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "tasks_total": self.tasks_total,
            "tasks_done": self.tasks_done,
            "outputs": dict(self.outputs),
            "error": None if self.error is None else {"code": self.error.code, "message": self.error.message},
            "owner": self.owner,
        }

    @classmethod
    def from_dict(cls, job_id: str, data: Mapping[str, Any]) -> Self:
        error = data.get("error")
        return cls(
            job_id=job_id,
            status=JobStatus(data["status"]),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            tasks_total=data.get("tasks_total", 0),
            tasks_done=data.get("tasks_done", 0),
            outputs=dict(data.get("outputs") or {}),
            error=None if error is None else JobError(error["code"], error["message"]),
            owner=data.get("owner", ""),
        )
