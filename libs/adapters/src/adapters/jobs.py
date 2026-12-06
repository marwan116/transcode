"""Job state by job ID: an in-memory store for the evals, Firestore in Cloud Run.

Both stores share the rules in advanced(): a status moves forward one step or
to FAILED, a status the job has already reached is a no-op, and a terminal job
never changes. record_task counts each task ID once, so redeliveries are safe.

Firestore layout: jobs/{job_id} holds Job.to_dict(); jobs/{job_id}/tasks/{task_id}
marks a counted task.
"""

import threading
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from contracts.job import Job, JobError
from contracts.status import TERMINAL, JobStatus, check_transition, reached


class JobMissing(LookupError):
    """No job document with this ID."""


class JobExists(ValueError):
    """A job with this ID already exists."""


class JobStore(Protocol):
    def create(self, job_id: str) -> Job: ...

    def get(self, job_id: str) -> Job | None: ...

    def advance(
        self,
        job_id: str,
        status: JobStatus,
        *,
        tasks_total: int | None = None,
        outputs: Mapping[str, str] | None = None,
        error: JobError | None = None,
    ) -> bool: ...

    def record_task(self, job_id: str, task_id: str) -> Job: ...


def _now() -> datetime:
    return datetime.now(UTC)


def advanced(
    job: Job,
    status: JobStatus,
    *,
    tasks_total: int | None = None,
    outputs: Mapping[str, str] | None = None,
    error: JobError | None = None,
) -> Job | None:
    """The job after moving to status, or None if nothing should change. Raises ValueError on a skipped step."""
    if job.status in TERMINAL or reached(job.status, status):
        return None
    check_transition(job.status, status)
    return replace(
        job,
        status=status,
        updated_at=_now(),
        tasks_total=job.tasks_total if tasks_total is None else tasks_total,
        outputs=job.outputs if outputs is None else dict(outputs),
        error=job.error if error is None else error,
    )


class MemoryJobStore:
    """Jobs in a dict. Used by the evals."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def create(self, job_id: str) -> Job:
        with self._lock:
            if job_id in self._jobs:
                raise JobExists(job_id)
            now = _now()
            job = Job(job_id, JobStatus.AWAITING_UPLOAD, created_at=now, updated_at=now)
            self._jobs[job_id] = job
            self._tasks[job_id] = set()
            return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def advance(self, job_id: str, status: JobStatus, **fields) -> bool:
        with self._lock:
            new = advanced(self._existing(job_id), status, **fields)
            if new is None:
                return False
            self._jobs[job_id] = new
            return True

    def record_task(self, job_id: str, task_id: str) -> Job:
        with self._lock:
            job = self._existing(job_id)
            if task_id in self._tasks[job_id]:
                return job
            self._tasks[job_id].add(task_id)
            job = replace(job, tasks_done=job.tasks_done + 1, updated_at=_now())
            self._jobs[job_id] = job
            return job

    def _existing(self, job_id: str) -> Job:
        if job_id not in self._jobs:
            raise JobMissing(job_id)
        return self._jobs[job_id]


class FirestoreJobStore:
    """Jobs in a Firestore database (Native mode). Each change is one transaction."""

    TRANSACTION_ATTEMPTS = 10  # every worker of a job writes the same document, so expect contention

    def __init__(self, database: str):
        from google.cloud import firestore

        self._firestore = firestore
        self._db = firestore.Client(database=database)
        self._jobs = self._db.collection("jobs")

    def create(self, job_id: str) -> Job:
        from google.api_core.exceptions import AlreadyExists

        now = _now()
        job = Job(job_id, JobStatus.AWAITING_UPLOAD, created_at=now, updated_at=now)
        try:
            self._jobs.document(job_id).create(job.to_dict())
        except AlreadyExists as exc:
            raise JobExists(job_id) from exc
        return job

    def get(self, job_id: str) -> Job | None:
        snap = self._jobs.document(job_id).get()
        return Job.from_dict(job_id, snap.to_dict()) if snap.exists else None

    def advance(self, job_id: str, status: JobStatus, **fields) -> bool:
        ref = self._jobs.document(job_id)

        @self._firestore.transactional
        def run(tx) -> bool:
            new = advanced(self._read(tx, ref, job_id), status, **fields)
            if new is None:
                return False
            tx.set(ref, new.to_dict())
            return True

        return run(self._transaction())

    def record_task(self, job_id: str, task_id: str) -> Job:
        ref = self._jobs.document(job_id)
        task_ref = ref.collection("tasks").document(task_id)

        @self._firestore.transactional
        def run(tx) -> Job:
            job = self._read(tx, ref, job_id)  # Firestore transactions read everything before writing
            if task_ref.get(transaction=tx).exists:
                return job
            job = replace(job, tasks_done=job.tasks_done + 1, updated_at=_now())
            tx.create(task_ref, {"recorded_at": job.updated_at})
            tx.update(ref, {"tasks_done": job.tasks_done, "updated_at": job.updated_at})
            return job

        return run(self._transaction())

    def _transaction(self):
        return self._db.transaction(max_attempts=self.TRANSACTION_ATTEMPTS)

    @staticmethod
    def _read(tx, ref, job_id: str) -> Job:
        snap = ref.get(transaction=tx)
        if not snap.exists:
            raise JobMissing(job_id)
        return Job.from_dict(job_id, snap.to_dict())
