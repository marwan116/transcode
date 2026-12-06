"""Finalizer service: a FinalizeJob joins each rendition into one MP4, once, and marks the job DONE."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adapters.jobs import MemoryJobStore
from adapters.store import LocalStore
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob
from contracts.paths import done_key, final_key, manifest_key, rendition_segment_key
from contracts.presets import by_name
from contracts.status import JobStatus
from evals.probe import probe
from evals.push import message_envelope, push_envelope
from finalizer.app import create_app
from splitter.split import split_source
from worker.transcode import transcode_segment

JOB = "j1"
RENDITION = "480p"  # one rendition keeps the fixture fast; the finalizer loops over the manifest the same way
DURATION_TOLERANCE_S = 0.5  # same bound as the local pipeline eval


@pytest.fixture(scope="module")
def transcoded(tmp_path_factory, source_video) -> list[Path]:
    """
    The worker's outputs for one rendition, made once per module.

        source.mp4 (30 s) ──split──► 3 segments ──transcode 480p──► 00000.ts 00001.ts 00002.ts
    """
    root = tmp_path_factory.mktemp("transcoded")
    segments = split_source(source_video, root / "segments")
    return [transcode_segment(seg, by_name(RENDITION), root / RENDITION / seg.name) for seg in segments]


@pytest.fixture
def store(tmp_path, transcoded):
    """
    A work bucket as the workers leave it when the last task is done.

        j1/manifest.json      {"segments": 3, "renditions": ["480p"]}
        j1/480p/00000.ts … 00002.ts
    """
    bucket = LocalStore(tmp_path / "work")
    bucket.write_text(manifest_key(JOB), Manifest(len(transcoded), (RENDITION,)).to_json())
    for index, segment in enumerate(transcoded):
        bucket.upload(segment, rendition_segment_key(JOB, RENDITION, index))
    return bucket


@pytest.fixture
def jobs(transcoded):
    """The job store with j1 transcoding, every task counted."""
    store = MemoryJobStore()
    store.create(JOB)
    store.advance(JOB, JobStatus.SPLITTING)
    store.advance(JOB, JobStatus.TRANSCODING, tasks_total=len(transcoded))
    for index in range(len(transcoded)):
        store.record_task(JOB, f"{RENDITION}-{index:05d}")
    return store


@pytest.fixture
def client(store, jobs):
    return TestClient(create_app(store, jobs))


def finalize_envelope() -> dict:
    return message_envelope(FinalizeJob(JOB))


def test_finalize_writes_one_mp4_per_rendition_then_done(client, store, source_video, tmp_path):
    """Each rendition becomes one MP4 at the preset size and source length, and done.json lists them."""
    response = client.post("/finalize", json=finalize_envelope())

    assert response.status_code == 204
    local = tmp_path / "out.mp4"
    store.download(final_key(JOB, RENDITION), local)
    info = probe(local)
    preset = by_name(RENDITION)
    assert (info.width, info.height) == (preset.width, preset.height)
    assert info.duration == pytest.approx(probe(source_video).duration, abs=DURATION_TOLERANCE_S)
    done = json.loads(store.read_text(done_key(JOB)))
    assert done == {"outputs": {RENDITION: final_key(JOB, RENDITION)}}


def test_repeated_job_does_no_work(client, store):
    """A second FinalizeJob after done.json exists is acked and writes nothing."""
    client.post("/finalize", json=finalize_envelope())
    (store.root / final_key(JOB, RENDITION)).unlink()  # if the rerun joined again, this file would come back

    response = client.post("/finalize", json=finalize_envelope())

    assert response.status_code == 200
    assert not store.exists(final_key(JOB, RENDITION))


def test_missing_segment_returns_500(client, store):
    """A gap in a rendition's segments returns 500 for retry, and the job is not marked done."""
    (store.root / rendition_segment_key(JOB, RENDITION, 1)).unlink()

    response = client.post("/finalize", json=finalize_envelope())

    assert response.status_code == 500
    assert not store.exists(done_key(JOB))


def test_malformed_body_is_acked(client, store):
    """Bytes that are not a FinalizeJob return 200 so Pub/Sub does not retry them."""
    response = client.post("/finalize", json=push_envelope(b"not json"))

    assert response.status_code == 200
    assert not store.exists(done_key(JOB))


def test_finished_job_is_done_with_its_outputs(client, jobs):
    """After the join, the job is DONE and lists the same outputs as done.json."""
    client.post("/finalize", json=finalize_envelope())

    job = jobs.get(JOB)
    assert job.status == JobStatus.DONE
    assert job.outputs == {RENDITION: final_key(JOB, RENDITION)}


def test_repeat_after_a_crash_still_marks_done(client, store, jobs):
    """done.json written but the status write lost: a redelivered FinalizeJob finishes the job without joining again."""
    jobs.advance(JOB, JobStatus.FINALIZING)
    store.write_text(done_key(JOB), json.dumps({"outputs": {RENDITION: final_key(JOB, RENDITION)}}))

    response = client.post("/finalize", json=finalize_envelope())

    assert response.status_code == 200
    assert not store.exists(final_key(JOB, RENDITION))
    job = jobs.get(JOB)
    assert job.status == JobStatus.DONE
    assert job.outputs == {RENDITION: final_key(JOB, RENDITION)}


def test_unknown_job_does_no_work(store):
    """A FinalizeJob for a job with no job document is acked and joins nothing."""
    client = TestClient(create_app(store, MemoryJobStore()))

    response = client.post("/finalize", json=finalize_envelope())

    assert response.status_code == 200
    assert not store.exists(done_key(JOB))
