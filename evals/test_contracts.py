"""L1: contract checks for presets, object keys, message bodies and the job manifest."""

import pytest

from contracts.job import new_job_id
from contracts.manifest import Manifest
from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import (
    done_key,
    final_key,
    job_from_source_key,
    manifest_key,
    rendition_segment_key,
    segment_key,
    source_key,
    tasks_published_key,
)
from contracts.presets import RENDITIONS, by_name


def test_renditions_have_even_dimensions():
    """Every preset has even width and height, which libx264 requires."""
    for rendition in RENDITIONS:
        assert rendition.width % 2 == 0
        assert rendition.height % 2 == 0


def test_unknown_rendition_name_raises():
    """Looking up a name that is not in the ladder fails loudly."""
    with pytest.raises(KeyError):
        by_name("4k")


def test_segment_keys_are_zero_padded():
    """Segment indices are five digits, so lexical order matches numeric order."""
    assert segment_key("j1", 3) == "j1/segments/00003.ts"
    assert rendition_segment_key("j1", "720p", 12) == "j1/720p/00012.ts"
    assert final_key("j1", "480p") == "j1/final/480p.mp4"


def test_transcode_task_round_trips_through_json():
    """A TranscodeTask decodes to the same value after encode and decode."""
    task = TranscodeTask("j1", "720p", 7)
    assert TranscodeTask.from_json(task.to_json()) == task


def test_finalize_job_round_trips_through_json():
    """A FinalizeJob decodes to the same value after encode and decode."""
    job = FinalizeJob("j1")
    assert FinalizeJob.from_json(job.to_json()) == job


def test_message_json_has_sorted_keys():
    """Message bodies use sorted keys, so producers in any language produce the same bytes."""
    assert TranscodeTask("j1", "720p", 7).to_json() == (
        '{"job_id": "j1", "rendition": "720p", "segment_index": 7}'
    )


def test_job_marker_keys():
    """Stage 2 job markers sit beside the segments, and done.json sits with the final outputs."""
    assert source_key("j1") == "j1/source.mp4"
    assert manifest_key("j1") == "j1/manifest.json"
    assert tasks_published_key("j1") == "j1/tasks.published"
    assert done_key("j1") == "j1/final/done.json"


@pytest.mark.parametrize(
    "name, job",
    [
        ("j1/source.mp4", "j1"),
        ("j1/notes.txt", None),       # another file in the job's folder
        ("source.mp4", None),         # no job folder
        ("a/j1/source.mp4", None),    # nested too deep
        ("/source.mp4", None),        # empty job ID
    ],
)
def test_job_from_source_key(name, job):
    """Only {job}/source.mp4 names a job; the splitter ignores every other object."""
    assert job_from_source_key(name) == job


def test_manifest_round_trips_through_json():
    """A Manifest decodes to the same value after encode and decode."""
    manifest = Manifest(segments=3, renditions=("1080p", "720p", "480p"))

    assert Manifest.from_json(manifest.to_json()) == manifest


def test_task_id_names_rendition_and_segment():
    """A task's ID is stable across redeliveries, so the worker can record it once."""
    assert TranscodeTask("j1", "720p", 7).task_id == "720p-00007"


def test_new_job_ids_are_unique_source_keys():
    """Each new job ID is distinct and round-trips through its source key."""
    ids = {new_job_id() for _ in range(100)}

    assert len(ids) == 100
    for job_id in ids:
        assert job_id.startswith("j-")
        assert job_from_source_key(source_key(job_id)) == job_id
