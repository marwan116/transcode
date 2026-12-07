"""Job store contract: statuses only move forward, repeats are no-ops, each task counts once,
and a person's new jobs are checked against their limits.

These run against MemoryJobStore. FirestoreJobStore implements the same contract
and is exercised by the cloud evals.
"""

from datetime import UTC, datetime, timedelta

import pytest

from adapters.jobs import JobExists, JobMissing, LimitExceeded, MemoryJobStore
from contracts.job import JobError
from contracts.limits import Limits
from contracts.status import JobStatus

JOB = "j-1"
TASKS = 9  # one 3-segment source × three renditions


@pytest.fixture
def jobs():
    """A store holding one job, just created by the API: AWAITING_UPLOAD, no tasks yet."""
    store = MemoryJobStore()
    store.create(JOB)
    return store


def transcoding(jobs: MemoryJobStore) -> None:
    """Move the job to TRANSCODING with its task total, as the splitter does."""
    jobs.advance(JOB, JobStatus.SPLITTING)
    jobs.advance(JOB, JobStatus.TRANSCODING, tasks_total=TASKS)


def test_new_job_awaits_upload_with_no_progress(jobs):
    """A created job starts at AWAITING_UPLOAD with zero counts, no outputs and no error."""
    job = jobs.get(JOB)

    assert job.status == JobStatus.AWAITING_UPLOAD
    assert (job.tasks_done, job.tasks_total) == (0, 0)
    assert job.outputs == {}
    assert job.error is None


def test_creating_a_taken_id_raises(jobs):
    """Job IDs are unique: creating one that exists raises instead of resetting it."""
    with pytest.raises(JobExists):
        jobs.create(JOB)


def test_unknown_job_is_none(jobs):
    assert jobs.get("j-nope") is None


def test_advance_one_step_writes_status_and_fields(jobs):
    """Moving forward one step returns True and stores the fields given with it."""
    assert jobs.advance(JOB, JobStatus.SPLITTING)
    assert jobs.advance(JOB, JobStatus.TRANSCODING, tasks_total=TASKS)

    job = jobs.get(JOB)
    assert job.status == JobStatus.TRANSCODING
    assert job.tasks_total == TASKS


def test_advance_to_a_reached_status_is_a_no_op(jobs):
    """A redelivered event asks for a status the job already has, or has passed: nothing changes."""
    transcoding(jobs)

    assert not jobs.advance(JOB, JobStatus.TRANSCODING, tasks_total=1)
    assert not jobs.advance(JOB, JobStatus.SPLITTING)
    job = jobs.get(JOB)
    assert job.status == JobStatus.TRANSCODING
    assert job.tasks_total == TASKS


def test_skipping_a_step_raises(jobs):
    """AWAITING_UPLOAD can't jump to TRANSCODING: that would skip the split."""
    with pytest.raises(ValueError):
        jobs.advance(JOB, JobStatus.TRANSCODING)


def test_failed_job_stays_failed(jobs):
    """A failed job keeps its error, and later steps are no-ops."""
    error = JobError("not_video", "ffmpeg could not split the source")
    assert jobs.advance(JOB, JobStatus.FAILED, error=error)

    assert not jobs.advance(JOB, JobStatus.SPLITTING)
    job = jobs.get(JOB)
    assert job.status == JobStatus.FAILED
    assert job.error == error


def test_done_job_keeps_its_outputs(jobs):
    """DONE stores the outputs; a repeated DONE changes nothing."""
    transcoding(jobs)
    jobs.advance(JOB, JobStatus.FINALIZING)
    assert jobs.advance(JOB, JobStatus.DONE, outputs={"480p": "j-1/final/480p.mp4"})

    assert not jobs.advance(JOB, JobStatus.DONE, outputs={})
    assert jobs.get(JOB).outputs == {"480p": "j-1/final/480p.mp4"}


def test_each_task_counts_once(jobs):
    """Recording the same task twice, as a redelivery would, counts it once."""
    transcoding(jobs)

    jobs.record_task(JOB, "720p-00000")
    jobs.record_task(JOB, "480p-00000")
    job = jobs.record_task(JOB, "720p-00000")

    assert job.tasks_done == 2
    assert job.tasks_total == TASKS


def test_recording_a_task_for_an_unknown_job_raises(jobs):
    """A task for a job the API never created can't be counted."""
    with pytest.raises(JobMissing):
        jobs.record_task("j-nope", "720p-00000")


def test_advancing_an_unknown_job_raises(jobs):
    with pytest.raises(JobMissing):
        jobs.advance("j-nope", JobStatus.SPLITTING)


# ---------------------------------------------------------------- owners and limits (Stage 4)

ALICE, BOB = "u-alice", "u-bob"
START = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


class Clock:
    """A settable clock for the store, so tests can step through the limit windows."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def owned(clock):
    """An empty store on the test clock."""
    return MemoryJobStore(clock=clock)


def create_finished(store: MemoryJobStore, job_id: str, owner: str) -> None:
    """Create a job under the limits and fail it at once, so it isn't active."""
    store.create(job_id, owner, limits=Limits())
    store.advance(job_id, JobStatus.FAILED, error=JobError("not_video", "test"))


def test_created_job_records_its_owner(owned):
    owned.create("j-a", ALICE)

    assert owned.get("j-a").owner == ALICE


def test_list_shows_only_the_owners_jobs_newest_first(owned, clock):
    """Each person sees their own jobs, most recent first; others' jobs never appear."""
    owned.create("j-a1", ALICE)
    clock.advance(minutes=1)
    owned.create("j-b1", BOB)
    clock.advance(minutes=1)
    owned.create("j-a2", ALICE)

    assert [j.job_id for j in owned.list_for(ALICE)] == ["j-a2", "j-a1"]
    assert [j.job_id for j in owned.list_for(BOB)] == ["j-b1"]


def test_list_is_capped(owned, clock):
    for i in range(5):
        owned.create(f"j-{i}", ALICE)
        clock.advance(seconds=1)

    assert [j.job_id for j in owned.list_for(ALICE, limit=2)] == ["j-4", "j-3"]


def test_create_past_the_hourly_limit_raises_and_creates_nothing(owned, clock):
    """The sixth job in an hour is refused with a retry time, and no job document is written."""
    for i in range(5):
        create_finished(owned, f"j-{i}", ALICE)
        clock.advance(minutes=1)

    with pytest.raises(LimitExceeded) as refused:
        owned.create("j-6", ALICE, limits=Limits())

    assert refused.value.refusal.code == "too_many_jobs"
    assert refused.value.refusal.retry_after > 0
    assert owned.get("j-6") is None


def test_limits_are_per_person(owned):
    """Alice at her limit doesn't stop Bob."""
    for i in range(5):
        create_finished(owned, f"j-{i}", ALICE)

    owned.create("j-b", BOB, limits=Limits())

    assert owned.get("j-b").owner == BOB


def test_hourly_window_frees_up(owned, clock):
    """An hour after the first of five jobs, a sixth is allowed."""
    for i in range(5):
        create_finished(owned, f"j-{i}", ALICE)

    clock.advance(hours=1, seconds=1)
    owned.create("j-6", ALICE, limits=Limits())

    assert owned.get("j-6") is not None


def test_create_without_limits_is_never_refused(owned):
    """Callers that pass no limits, such as other services' evals, aren't limited."""
    for i in range(7):
        owned.create(f"j-{i}", ALICE)

    assert len(owned.list_for(ALICE)) == 7
