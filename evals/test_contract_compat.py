"""L8: the current code reads every message and document shape the previous release writes.

evals/fixtures/messages/ holds one sample per shape, as the previous release writes it. A release
that changes a shape adds the new sample and keeps the old one until the change completes
(docs/stages/05-delivery/cd.md, contract compatibility).
"""

import json
from dataclasses import fields
from datetime import datetime
from pathlib import Path

import pytest

from contracts.job import Job
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import job_from_source_key

FIXTURES = Path(__file__).parent / "fixtures" / "messages"
MESSAGES = [TranscodeTask, FinalizeJob]


def fixture(name: str) -> str:
    """The raw text of one committed sample."""
    return (FIXTURES / f"{name}.json").read_text()


def job_document() -> tuple[str, dict]:
    """The Firestore sample, with timestamps as the datetimes Firestore returns."""
    sample = json.loads(fixture("Job"))
    document = sample["document"]
    for key in ("created_at", "updated_at"):
        document[key] = datetime.fromisoformat(document[key])
    return sample["job_id"], document


@pytest.mark.parametrize("message", MESSAGES, ids=lambda m: m.__name__)
def test_message_sample_reads_and_round_trips(message):
    """The current reader parses the previous release's body and writes the same JSON back."""
    raw = fixture(message.__name__)

    parsed = message.from_json(raw)

    assert json.loads(parsed.to_json()) == json.loads(raw)


@pytest.mark.parametrize("message", MESSAGES, ids=lambda m: m.__name__)
def test_message_sample_fields_are_all_still_declared(message):
    """Every field the previous release writes is still declared, so none is dropped silently."""
    declared = {f.name for f in fields(message)}

    assert set(json.loads(fixture(message.__name__))) <= declared


@pytest.mark.parametrize("message", MESSAGES, ids=lambda m: m.__name__)
def test_message_reader_ignores_a_field_from_a_newer_release(message):
    """A body with a field this release doesn't know still parses: an older revision reading a
    newer one's message during a rollout."""
    body = json.loads(fixture(message.__name__)) | {"added_in_a_later_release": 1}

    parsed = message.from_json(json.dumps(body))

    assert parsed == message.from_json(fixture(message.__name__))


def test_manifest_sample_reads():
    """The current finalizer and worker read the previous splitter's manifest."""
    manifest = Manifest.from_json(fixture("Manifest"))

    assert manifest.task_count == 45
    assert json.loads(manifest.to_json()) == json.loads(fixture("Manifest"))


def test_upload_event_sample_names_a_job():
    """The splitter finds the job in the Eventarc Cloud Storage event that Google sends."""
    event = json.loads(fixture("UploadEvent"))

    assert job_from_source_key(event["name"]) == "j-0123456789abcdef"


def test_job_document_sample_reads_and_round_trips():
    """The current code reads a job document the previous release stored, field for field."""
    job_id, document = job_document()

    job = Job.from_dict(job_id, document)

    assert job.to_dict() == document
