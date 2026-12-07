"""Job state by job ID: an in-memory store for the evals, Firestore in Cloud Run.

Both stores share the rules in advanced(): a status moves forward one step or
to FAILED, a status the job has already reached is a no-op, and a terminal job
never changes. record_task counts each task ID once, so redeliveries are safe.
create() with limits checks the owner's recent jobs (contracts.limits) and
writes the job only if they allow it.

Firestore layout: jobs/{job_id} holds Job.to_dict(); jobs/{job_id}/tasks/{task_id}
marks a counted task; users/{owner} is written with each limited create, so two
creates for one person conflict and run one after the other.
"""

import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from contracts.job import Job, JobError
from contracts.limits import LOOKBACK, Limits, Refusal, check
from contracts.status import TERMINAL, JobStatus, check_transition, reached

LIST_MAX = 50


class JobMissing(LookupError):
    """No job document with this ID."""


class JobExists(ValueError):
    """A job with this ID already exists."""


class LimitExceeded(Exception):
    """The owner may not start another job now; refusal says why and when to retry."""

    def __init__(self, refusal: Refusal):
        super().__init__(refusal.message)
        self.refusal = refusal


class JobStore(Protocol):
    def create(self, job_id: str, owner: str = "", limits: Limits | None = None) -> Job: ...

    def get(self, job_id: str) -> Job | None: ...

    def list_for(self, owner: str, limit: int = LIST_MAX) -> list[Job]: ...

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
    """Jobs in a dict. Used by the evals; clock sets creation times, so tests can step through limit windows."""

    def __init__(self, clock: Callable[[], datetime] = _now) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, set[str]] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def create(self, job_id: str, owner: str = "", limits: Limits | None = None) -> Job:
        with self._lock:
            if job_id in self._jobs:
                raise JobExists(job_id)
            now = self._clock()
            if limits is not None:
                recent = [j for j in self._jobs.values() if j.owner == owner and now - j.created_at < LOOKBACK]
                _enforce(check(recent, now, limits))
            job = Job(job_id, JobStatus.AWAITING_UPLOAD, created_at=now, updated_at=now, owner=owner)
            self._jobs[job_id] = job
            self._tasks[job_id] = set()
            return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list_for(self, owner: str, limit: int = LIST_MAX) -> list[Job]:
        owned = [j for j in self._jobs.values() if j.owner == owner]
        return sorted(owned, key=lambda j: j.created_at, reverse=True)[:limit]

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
        self._users = self._db.collection("users")

    def create(self, job_id: str, owner: str = "", limits: Limits | None = None) -> Job:
        now = _now()
        job = Job(job_id, JobStatus.AWAITING_UPLOAD, created_at=now, updated_at=now, owner=owner)
        if limits is None:
            self._create_unlimited(job)
            return job
        ref, user_ref = self._jobs.document(job_id), self._users.document(owner)

        @self._firestore.transactional
        def run(tx) -> None:
            user_ref.get(transaction=tx)  # read, then written below: concurrent creates for one owner conflict
            recent = [Job.from_dict(s.id, s.to_dict()) for s in self._owned_since(owner, now - LOOKBACK).get(transaction=tx)]
            if ref.get(transaction=tx).exists:
                raise JobExists(job_id)
            _enforce(check(recent, now, limits))
            tx.create(ref, job.to_dict())
            tx.set(user_ref, {"last_job_at": now})

        run(self._transaction())
        return job

    def get(self, job_id: str) -> Job | None:
        snap = self._jobs.document(job_id).get()
        return Job.from_dict(job_id, snap.to_dict()) if snap.exists else None

    def list_for(self, owner: str, limit: int = LIST_MAX) -> list[Job]:
        query = self._owned_since(owner, None).limit(limit)
        return [Job.from_dict(s.id, s.to_dict()) for s in query.stream()]

    def _create_unlimited(self, job: Job) -> None:
        from google.api_core.exceptions import AlreadyExists

        try:
            self._jobs.document(job.job_id).create(job.to_dict())
        except AlreadyExists as exc:
            raise JobExists(job.job_id) from exc

    def _owned_since(self, owner: str, since: datetime | None):
        """The owner's jobs, newest first; served by the (owner, created_at desc) index."""
        query = self._jobs.where(filter=self._firestore.FieldFilter("owner", "==", owner))
        if since is not None:
            query = query.where(filter=self._firestore.FieldFilter("created_at", ">=", since))
        return query.order_by("created_at", direction=self._firestore.Query.DESCENDING)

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


def _enforce(refusal: Refusal | None) -> None:
    if refusal is not None:
        raise LimitExceeded(refusal)
