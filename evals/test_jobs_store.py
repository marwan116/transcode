"""Job store contract: statuses only move forward, repeats are no-ops, and each task counts once.

These run against MemoryJobStore. FirestoreJobStore implements the same contract
and is exercised by the cloud evals.
"""

import pytest

from adapters.jobs import JobExists, JobMissing, MemoryJobStore
from contracts.job import JobError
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
