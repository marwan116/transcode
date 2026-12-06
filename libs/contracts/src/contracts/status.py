"""Job lifecycle: statuses, the transitions services may make, and progress percent.

Services call check_transition before writing a new status, and reached to
treat a repeated request for a status as a no-op. percent never returns 100,
so only a DONE job can show 100.
"""

from enum import StrEnum


class JobStatus(StrEnum):
    AWAITING_UPLOAD = "AWAITING_UPLOAD"
    SPLITTING = "SPLITTING"
    TRANSCODING = "TRANSCODING"
    FINALIZING = "FINALIZING"
    DONE = "DONE"
    FAILED = "FAILED"


TERMINAL: frozenset[JobStatus] = frozenset({JobStatus.DONE, JobStatus.FAILED})

_FORWARD = {
    JobStatus.AWAITING_UPLOAD: JobStatus.SPLITTING,
    JobStatus.SPLITTING: JobStatus.TRANSCODING,
    JobStatus.TRANSCODING: JobStatus.FINALIZING,
    JobStatus.FINALIZING: JobStatus.DONE,
}

TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    status: frozenset({_FORWARD[status], JobStatus.FAILED}) if status in _FORWARD else frozenset()
    for status in JobStatus
}


def check_transition(src: JobStatus, dst: JobStatus) -> None:
    """Raise ValueError unless a job may move from src to dst."""
    if dst not in TRANSITIONS[src]:
        raise ValueError(f"illegal job transition: {src} -> {dst}")


_ORDER = [JobStatus.AWAITING_UPLOAD, JobStatus.SPLITTING, JobStatus.TRANSCODING, JobStatus.FINALIZING, JobStatus.DONE]


def reached(current: JobStatus, target: JobStatus) -> bool:
    """True if a job at current is at target or past it on the forward path. FAILED reaches only itself."""
    if JobStatus.FAILED in (current, target):
        return current == target
    return _ORDER.index(current) >= _ORDER.index(target)


def percent(tasks_done: int, tasks_total: int) -> int:
    """Return 0-99 progress; 0 when there are no tasks yet."""
    if tasks_total <= 0:
        return 0
    return min(99, tasks_done * 100 // tasks_total)
