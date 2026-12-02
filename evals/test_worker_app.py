"""L2 worker service: Pub/Sub pushes produce the right output and the right ack or retry."""

import base64
import shutil

import pytest
from fastapi.testclient import TestClient

from contracts.messages import TranscodeTask
from contracts.paths import rendition_segment_key, segment_key
from contracts.presets import by_name
from evals.probe import probe
from splitter.split import split_source
from worker.app import create_app
from worker.storage import LocalStore

JOB = "j1"
SEGMENT = 0


def push_envelope(data: bytes) -> dict:
    """Wrap raw bytes the way Pub/Sub's push endpoint does."""
    return {"message": {"data": base64.b64encode(data).decode(), "messageId": "m1"}, "subscription": "s"}


def task_envelope(rendition: str, index: int = SEGMENT) -> dict:
    return push_envelope(TranscodeTask(JOB, rendition, index).to_json().encode())


@pytest.fixture
def store(tmp_path, source_video):
    """A local bucket with segment 0 already uploaded, as the splitter would leave it."""
    bucket = LocalStore(tmp_path / "bucket")
    segments = split_source(source_video, tmp_path / "segments")
    bucket.upload(segments[SEGMENT], segment_key(JOB, SEGMENT))
    return bucket


@pytest.fixture
def client(store):
    return TestClient(create_app(store))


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
    (store.root / segment_key(JOB, SEGMENT)).unlink()

    response = client.post("/tasks", json=task_envelope("480p"))

    assert response.status_code == 200
    assert not (store.root / rendition_segment_key(JOB, "480p", SEGMENT)).exists()


def test_ffmpeg_failure_returns_500_for_retry(client, store):
    """A corrupt segment makes ffmpeg fail, so the worker returns 500 and Pub/Sub retries."""
    (store.root / segment_key(JOB, SEGMENT)).write_bytes(b"\x00" * 1024)

    response = client.post("/tasks", json=task_envelope("480p"))

    assert response.status_code == 500
