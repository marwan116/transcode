"""Worker service: Pub/Sub pushes produce the right output, the right ack or retry, and a counted fan-in."""

import pytest
from fastapi.testclient import TestClient

from adapters.jobs import MemoryJobStore
from adapters.pubsub import MemoryPublisher
from adapters.store import LocalStore
from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import done_key, rendition_segment_key, segment_key
from contracts.presets import RENDITIONS, by_name
from contracts.status import JobStatus
from evals.probe import probe
from evals.push import message_envelope, push_envelope
from splitter.split import split_source
from worker.app import create_app

JOB = "j1"
SEGMENT = 0
FINALIZE_TOPIC = "finalize-jobs"
LAST_RENDITION = "480p"  # the task each fan-in test runs; the other tasks are recorded first
OTHER_RENDITIONS = [r.name for r in RENDITIONS if r.name != LAST_RENDITION]


def task_envelope(rendition: str, index: int = SEGMENT) -> dict:
    return message_envelope(TranscodeTask(JOB, rendition, index))


@pytest.fixture
def store(tmp_path, source_video):
    """A local bucket with segment 0 already uploaded, as the splitter would leave it."""
    bucket = LocalStore(tmp_path / "bucket")
    segments = split_source(source_video, tmp_path / "segments")
    bucket.upload(segments[SEGMENT], segment_key(JOB, SEGMENT))
    return bucket


@pytest.fixture
def jobs():
    """
    The job store with j1 transcoding a one-segment source: 1 segment × 3 renditions = 3 tasks.
    """
    store = MemoryJobStore()
    store.create(JOB)
    store.advance(JOB, JobStatus.SPLITTING)
    store.advance(JOB, JobStatus.TRANSCODING, tasks_total=len(RENDITIONS))
    return store


@pytest.fixture
def publisher():
    return MemoryPublisher()


@pytest.fixture
def client(store, publisher, jobs):
    return TestClient(create_app(store, publisher, FINALIZE_TOPIC, jobs))


class FailingPublisher(MemoryPublisher):
    """A publisher whose every publish raises, as when Pub/Sub is unreachable."""

    def publish(self, topic: str, data: str) -> None:
        raise ConnectionError("pubsub unavailable")


def record_tasks(jobs: MemoryJobStore, renditions: list[str]) -> None:
    """Record segment 0 of each rendition as done, as other workers would have."""
    for rendition in renditions:
        jobs.record_task(JOB, TranscodeTask(JOB, rendition, SEGMENT).task_id)


def finalize_messages(publisher: MemoryPublisher) -> list[FinalizeJob]:
    return [FinalizeJob.from_json(data) for topic, data in publisher.messages if topic == FINALIZE_TOPIC]


def test_push_writes_the_rendition_segment(client, store):
    """A valid task returns 204 and writes one segment at the preset's size."""
    response = client.post("/tasks", json=task_envelope("720p"))

    assert response.status_code == 204
    out = store.root / rendition_segment_key(JOB, "720p", SEGMENT)
    info = probe(out)
    assert (info.width, info.height) == (by_name("720p").width, by_name("720p").height)


def test_malformed_body_is_acked_and_dropped(client, store):
    """Bytes that are not a TranscodeTask return 200 so Pub/Sub does not retry them forever."""
    response = client.post("/tasks", json=push_envelope(b"not json"))

    assert response.status_code == 200
    outputs = [p for p in (store.root / JOB).rglob("*.ts") if "segments" not in p.parts]
    assert outputs == []


def test_unknown_rendition_is_acked_and_dropped(client):
    """A rendition name outside the preset ladder returns 200 without any work."""
    response = client.post("/tasks", json=task_envelope("4k"))

    assert response.status_code == 200


def test_missing_segment_is_acked(client, store):
    """A task whose input segment is gone returns 200, since a retry cannot bring it back."""
    (store.root / segment_key(JOB, SEGMENT)).unlink()  # LocalStore keys are paths under root

    response = client.post("/tasks", json=task_envelope("480p"))

    assert response.status_code == 200
    assert not (store.root / rendition_segment_key(JOB, "480p", SEGMENT)).exists()


def test_ffmpeg_failure_returns_500_for_retry(client, store):
    """A corrupt segment makes ffmpeg fail, so the worker returns 500 and Pub/Sub retries."""
    (store.root / segment_key(JOB, SEGMENT)).write_bytes(b"\x00" * 1024)

    response = client.post("/tasks", json=task_envelope("480p"))

    assert response.status_code == 500


def test_task_that_reaches_the_total_publishes_finalize(client, jobs, publisher):
    """With every other task recorded, the last task's worker counts it and publishes one FinalizeJob."""
    record_tasks(jobs, OTHER_RENDITIONS)

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert jobs.get(JOB).tasks_done == len(RENDITIONS)
    assert finalize_messages(publisher) == [FinalizeJob(JOB)]


def test_task_that_leaves_work_publishes_nothing(client, store, jobs, publisher):
    """With another task still open, the worker writes its output, counts it, and publishes nothing."""
    record_tasks(jobs, OTHER_RENDITIONS[:1])

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert store.exists(rendition_segment_key(JOB, LAST_RENDITION, SEGMENT))
    assert jobs.get(JOB).tasks_done == 2
    assert publisher.messages == []


def test_redelivered_task_counts_once(client, jobs, publisher):
    """A task delivered twice adds one to the count, so it can't stand in for a task that hasn't run."""
    record_tasks(jobs, OTHER_RENDITIONS[:1])

    client.post("/tasks", json=task_envelope(LAST_RENDITION))
    client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert jobs.get(JOB).tasks_done == 2
    assert publisher.messages == []


def test_finished_job_is_not_finalized_again(client, store, jobs, publisher):
    """A redelivered last task after done.json exists publishes nothing: the job is already joined."""
    record_tasks(jobs, OTHER_RENDITIONS)
    store.write_text(done_key(JOB), "{}")

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert publisher.messages == []


def test_failed_finalize_publish_is_retried(store, jobs):
    """A failed publish returns 500; the redelivered task counts nothing new but publishes this time."""
    record_tasks(jobs, OTHER_RENDITIONS)
    failing = TestClient(create_app(store, FailingPublisher(), FINALIZE_TOPIC, jobs))
    publisher = MemoryPublisher()
    working = TestClient(create_app(store, publisher, FINALIZE_TOPIC, jobs))

    first = failing.post("/tasks", json=task_envelope(LAST_RENDITION))
    retry = working.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert first.status_code == 500
    assert retry.status_code == 204
    assert jobs.get(JOB).tasks_done == len(RENDITIONS)
    assert finalize_messages(publisher) == [FinalizeJob(JOB)]


def test_task_for_an_unknown_job_skips_fan_in(store, publisher):
    """A task for a job with no job document (published by hand, as in Stage 1) succeeds and publishes nothing."""
    client = TestClient(create_app(store, publisher, FINALIZE_TOPIC, MemoryJobStore()))

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert publisher.messages == []
