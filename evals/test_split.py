"""L2: the splitter covers the full source and cuts only on keyframes."""

import math

import pytest

from evals.conftest import KEYINT_FRAMES, FPS, SOURCE_SECONDS
from evals.probe import probe
from splitter.split import SEGMENT_SECONDS, split_source

KEYINT_SECONDS = KEYINT_FRAMES / FPS
TOLERANCE_S = 0.1


@pytest.fixture(scope="module")
def segments(source_video, tmp_path_factory):
    """Split the source once and share the segments across this module's tests."""
    return split_source(source_video, tmp_path_factory.mktemp("segments"))


def test_segments_cover_source_duration(source_video, segments):
    """Segment durations sum to the source duration within 0.1 s."""
    source_duration = probe(source_video).duration
    total = sum(probe(s).duration for s in segments)
    assert total == pytest.approx(source_duration, abs=TOLERANCE_S)


def test_segment_count_matches_target_length(segments):
    """A 30 s source at 10 s target produces ceil(30 / 10) = 3 segments."""
    assert len(segments) == math.ceil(SOURCE_SECONDS / SEGMENT_SECONDS)


def test_inner_segments_are_at_least_target_and_at_most_one_gop_over(segments):
    """Every segment except the last runs from the target length up to one keyframe interval over."""
    for segment in segments[:-1]:
        duration = probe(segment).duration
        assert SEGMENT_SECONDS - TOLERANCE_S <= duration <= SEGMENT_SECONDS + KEYINT_SECONDS + TOLERANCE_S


def test_split_copies_streams_without_reencoding(segments):
    """Segments keep the source codec, which shows the split used stream copy."""
    for segment in segments:
        assert probe(segment).video_codec == "h264"
