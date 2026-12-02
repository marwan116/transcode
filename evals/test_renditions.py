"""L2: each preset produces a segment with its frame size, H.264 video and an audio track."""

import pytest

from contracts.presets import RENDITIONS
from evals.probe import probe
from splitter.split import split_source
from worker.transcode import transcode_segment

DURATION_TOLERANCE_S = 0.1


@pytest.mark.parametrize("rendition", RENDITIONS, ids=lambda r: r.name)
def test_rendition_matches_preset(rendition, source_video, tmp_path):
    """Transcoding one segment yields the preset's size, H.264 video, audio and the segment's duration."""
    # The first segment is enough: every segment goes through the same ffmpeg call.
    segment = split_source(source_video, tmp_path / "segments")[0]
    output = transcode_segment(segment, rendition, tmp_path / "out.ts")

    info = probe(output)
    assert (info.width, info.height) == (rendition.width, rendition.height)
    assert info.video_codec == "h264"
    assert info.has_audio
    assert info.duration == pytest.approx(probe(segment).duration, abs=DURATION_TOLERANCE_S)
