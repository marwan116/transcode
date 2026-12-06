"""Worker service: Pub/Sub pushes produce the right output, the right ack or retry, and one fan-in signal."""

import pytest
from fastapi.testclient import TestClient

from adapters.pubsub import MemoryPublisher
from adapters.store import LocalStore
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import done_key, manifest_key, rendition_segment_key, segment_key
from contracts.presets import RENDITIONS, by_name
from evals.probe import probe
from evals.push import message_envelope, push_envelope
from splitter.split import split_source
from worker.app import create_app

JOB = "j1"
SEGMENT = 0
FINALIZE_TOPIC = "finalize-jobs"
LAST_RENDITION = "480p"  # the task each fan-in test runs; the other outputs are put in place first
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
def publisher():
    return MemoryPublisher()


@pytest.fixture
def client(store, publisher):
    return TestClient(create_app(store, publisher, FINALIZE_TOPIC))


class FailingPublisher(MemoryPublisher):
    """A publisher whose every publish raises, as when Pub/Sub is unreachable."""

    def publish(self, topic: str, data: str) -> None:
        raise ConnectionError("pubsub unavailable")


def one_segment_job(store: LocalStore, outputs_in_place: list[str]) -> None:
    """
    Write a one-segment manifest and stand-in outputs for the given renditions.

        j1/manifest.json      {"segments": 1, "renditions": all three}
        j1/<rendition>/00000.ts  for each rendition in outputs_in_place

    The worker only counts outputs, so the stand-ins need not be real video.
    """
    store.write_text(manifest_key(JOB), Manifest(1, tuple(r.name for r in RENDITIONS)).to_json())
    for rendition in outputs_in_place:
        store.write_text(rendition_segment_key(JOB, rendition, SEGMENT), "stand-in")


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


def test_task_that_completes_the_set_publishes_finalize(client, store, publisher):
    """With every other output in place, the last task's worker publishes one FinalizeJob for the job."""
    one_segment_job(store, outputs_in_place=OTHER_RENDITIONS)

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert finalize_messages(publisher) == [FinalizeJob(JOB)]


def test_task_that_leaves_work_publishes_nothing(client, store, publisher):
    """With another rendition still missing, the worker writes its output and publishes nothing."""
    one_segment_job(store, outputs_in_place=OTHER_RENDITIONS[:1])

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert store.exists(rendition_segment_key(JOB, LAST_RENDITION, SEGMENT))
    assert publisher.messages == []


def test_finished_job_is_not_finalized_again(client, store, publisher):
    """A redelivered last task after done.json exists publishes nothing: the job is already joined."""
    one_segment_job(store, outputs_in_place=OTHER_RENDITIONS)
    store.write_text(done_key(JOB), "{}")

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert publisher.messages == []


def test_failed_finalize_publish_returns_500(store):
    """If FinalizeJob can't be published, the worker returns 500 so Pub/Sub redelivers and the check runs again."""
    one_segment_job(store, outputs_in_place=OTHER_RENDITIONS)
    client = TestClient(create_app(store, FailingPublisher(), FINALIZE_TOPIC))

    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 500


def test_job_without_manifest_skips_fan_in(client, store, publisher):
    """A task for a job with no manifest (published by hand, as in Stage 1) succeeds and publishes nothing."""
    response = client.post("/tasks", json=task_envelope(LAST_RENDITION))

    assert response.status_code == 204
    assert publisher.messages == []
