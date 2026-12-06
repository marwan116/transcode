"""Splitter service: an upload for a known job becomes segments, a manifest, a status and one task per (rendition, segment)."""

import pytest
from fastapi.testclient import TestClient

from adapters.jobs import MemoryJobStore
from adapters.pubsub import MemoryPublisher
from adapters.store import LocalStore
from contracts.manifest import Manifest
from contracts.messages import TranscodeTask
from contracts.paths import manifest_key, segment_key, source_key, tasks_published_key
from contracts.presets import RENDITIONS
from contracts.status import JobStatus
from splitter.app import create_app

JOB = "j1"
TASKS_TOPIC = "transcode-tasks"
RAW_BUCKET = "raw"
SEGMENTS = 3  # the 30 s fixture has a keyframe every 2 s, so 10 s cuts land exactly


def upload_event(name: str) -> dict:
    """The body Eventarc sends for a finalized object: its metadata, not its bytes."""
    return {"bucket": RAW_BUCKET, "name": name, "contentType": "video/mp4"}


EVENT_HEADERS = {
    "ce-type": "google.cloud.storage.object.v1.finalized",
    "ce-source": f"//storage.googleapis.com/projects/_/buckets/{RAW_BUCKET}",
    "ce-id": "e1",
    "ce-specversion": "1.0",
}


class OrderCheckingPublisher(MemoryPublisher):
    """Records messages, and what the work bucket and the job held when the first one went out."""

    def __init__(self, work: LocalStore, jobs: MemoryJobStore):
        super().__init__()
        self.work = work
        self.jobs = jobs
        self.state_at_first_publish: tuple[bool, bool] | None = None
        self.job_at_first_publish = None

    def publish(self, topic: str, data: str) -> None:
        if self.state_at_first_publish is None:
            self.state_at_first_publish = (
                self.work.exists(manifest_key(JOB)),
                self.work.exists(tasks_published_key(JOB)),
            )
            self.job_at_first_publish = self.jobs.get(JOB)
        super().publish(topic, data)


@pytest.fixture
def raw(tmp_path, source_video):
    """
    The raw bucket with one upload in it.

        raw/
          j1/source.mp4     30 s, 1920×1080, keyframe every 2 s
    """
    bucket = LocalStore(tmp_path / "raw")
    bucket.upload(source_video, source_key(JOB))
    return bucket


@pytest.fixture
def work(tmp_path):
    """An empty work bucket."""
    return LocalStore(tmp_path / "work")


@pytest.fixture
def jobs():
    """The job store with j1 created by the API, so its upload is expected."""
    store = MemoryJobStore()
    store.create(JOB)
    return store


@pytest.fixture
def publisher(work, jobs):
    return OrderCheckingPublisher(work, jobs)


@pytest.fixture
def client(raw, work, publisher, jobs):
    return TestClient(create_app(raw, work, publisher, TASKS_TOPIC, jobs))


def published_tasks(publisher: MemoryPublisher) -> list[TranscodeTask]:
    return [TranscodeTask.from_json(data) for topic, data in publisher.messages if topic == TASKS_TOPIC]


def test_upload_is_split_and_fanned_out(client, work, publisher):
    """A source upload writes every segment and the manifest, then publishes one task per (rendition, segment)."""
    response = client.post("/upload", json=upload_event(source_key(JOB)), headers=EVENT_HEADERS)

    assert response.status_code == 204
    for index in range(SEGMENTS):
        assert work.exists(segment_key(JOB, index))
    manifest = Manifest.from_json(work.read_text(manifest_key(JOB)))
    assert manifest == Manifest(segments=SEGMENTS, renditions=tuple(r.name for r in RENDITIONS))
    expected = {TranscodeTask(JOB, r.name, i) for r in RENDITIONS for i in range(SEGMENTS)}
    tasks = published_tasks(publisher)
    assert len(tasks) == len(expected)
    assert set(tasks) == expected


def test_manifest_is_written_before_tasks_and_marker_after(client, work, publisher):
    """Workers need the manifest when their task arrives; the marker means every publish returned."""
    client.post("/upload", json=upload_event(source_key(JOB)), headers=EVENT_HEADERS)

    manifest_existed, marker_existed = publisher.state_at_first_publish
    assert manifest_existed
    assert not marker_existed
    assert work.exists(tasks_published_key(JOB))


def test_repeated_event_publishes_nothing_more(client, publisher):
    """Eventarc delivers at least once. A second delivery of the same upload finds the marker and skips."""
    client.post("/upload", json=upload_event(source_key(JOB)), headers=EVENT_HEADERS)
    first = len(publisher.messages)

    response = client.post("/upload", json=upload_event(source_key(JOB)), headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert len(publisher.messages) == first


@pytest.mark.parametrize("name", [f"{JOB}/notes.txt", "source.mp4", f"a/{JOB}/source.mp4"])
def test_other_objects_are_ignored(client, work, publisher, name):
    """Only {job}/source.mp4 starts a job. Anything else in the raw bucket is acked and left alone."""
    response = client.post("/upload", json=upload_event(name), headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert publisher.messages == []
    assert work.list("") == []


def test_non_video_upload_fails_the_job(client, raw, work, jobs, publisher, tmp_path):
    """A file ffmpeg can't split returns 200, since a retry can't fix it, publishes nothing and fails the job."""
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"\x00" * 4096)
    raw.upload(junk, source_key("j2"))
    jobs.create("j2")

    response = client.post("/upload", json=upload_event(source_key("j2")), headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert publisher.messages == []
    assert not work.exists(tasks_published_key("j2"))
    job = jobs.get("j2")
    assert job.status == JobStatus.FAILED
    assert job.error.code == "not_video"


def test_missing_source_fails_the_job(client, jobs, publisher):
    """An event for a job whose source is gone returns 200 and fails the job as source_missing."""
    jobs.create("j3")

    response = client.post("/upload", json=upload_event(source_key("j3")), headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert publisher.messages == []
    assert jobs.get("j3").error.code == "source_missing"


def test_upload_for_an_unknown_job_is_ignored(client, raw, source_video, work, publisher):
    """An upload the API didn't create a job for is acked and never split."""
    raw.upload(source_video, source_key("j-stranger"))

    response = client.post("/upload", json=upload_event(source_key("j-stranger")), headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert publisher.messages == []
    assert work.list("") == []


def test_job_is_transcoding_with_its_total_before_the_first_task(client, jobs, publisher):
    """Workers count against tasks_total, so it is set before any task can finish."""
    client.post("/upload", json=upload_event(source_key(JOB)), headers=EVENT_HEADERS)

    job = publisher.job_at_first_publish
    assert job.status == JobStatus.TRANSCODING
    assert job.tasks_total == SEGMENTS * len(RENDITIONS)
    assert jobs.get(JOB).status == JobStatus.TRANSCODING


def test_malformed_event_is_acked(client, publisher):
    """A body without an object name returns 200 so Eventarc does not retry it."""
    response = client.post("/upload", json={"unexpected": True}, headers=EVENT_HEADERS)

    assert response.status_code == 200
    assert publisher.messages == []
