"""L1: contract checks for presets, object keys and message bodies."""

import pytest

from contracts.messages import FinalizeJob, TranscodeTask
from contracts.paths import final_key, rendition_segment_key, segment_key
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
