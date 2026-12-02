"""L3: the local pipeline turns one source into one MP4 per preset, each at source length."""

import pytest

from contracts.presets import RENDITIONS
from evals.probe import probe
from run_local import run_pipeline

DURATION_TOLERANCE_S = 0.5


@pytest.mark.slow
def test_pipeline_outputs_one_mp4_per_rendition(source_video, tmp_path):
    """Every preset gets a final MP4 at its frame size and within 0.5 s of the source duration."""
    outputs = run_pipeline(source_video, tmp_path)

    assert set(outputs) == {r.name for r in RENDITIONS}
    source_duration = probe(source_video).duration
    for rendition in RENDITIONS:
        info = probe(outputs[rendition.name])
        assert (info.width, info.height) == (rendition.width, rendition.height)
        assert info.duration == pytest.approx(source_duration, abs=DURATION_TOLERANCE_S)
