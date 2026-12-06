"""Stage 2 cloud eval: a file uploaded to the raw bucket ends as one correct MP4 per rendition.

Needs a deployed stack. Upload with `make upload`, then run `make verify JOB=…`, which sets
TRANSCODE_RAW_BUCKET, TRANSCODE_WORK_BUCKET and TRANSCODE_JOB_ID.
"""

import json
import os
import time

import pytest
from google.cloud import storage

from contracts.manifest import Manifest
from contracts.paths import done_key, final_key, manifest_key, source_key
from contracts.presets import by_name
from evals.probe import probe

RAW_BUCKET = os.environ.get("TRANSCODE_RAW_BUCKET", "")
WORK_BUCKET = os.environ.get("TRANSCODE_WORK_BUCKET", "")
JOB = os.environ.get("TRANSCODE_JOB_ID", "")
TIMEOUT_S = 900  # split, 9 transcodes and the join, with cold starts on all three services
POLL_S = 10
DURATION_TOLERANCE_S = 0.5  # same bound as the local pipeline eval

pytestmark = [
    pytest.mark.cloud,
    pytest.mark.skipif(
        not (RAW_BUCKET and WORK_BUCKET and JOB),
        reason="set TRANSCODE_RAW_BUCKET, TRANSCODE_WORK_BUCKET and TRANSCODE_JOB_ID",
    ),
]


def _wait_for_done(bucket) -> dict:
    """Poll until the finalizer writes done.json, then return it; fail at the timeout."""
    deadline = time.monotonic() + TIMEOUT_S
    blob = bucket.blob(done_key(JOB))
    while not blob.exists():
        if time.monotonic() > deadline:
            pytest.fail(f"no {done_key(JOB)} after {TIMEOUT_S} s")
        time.sleep(POLL_S)
    return json.loads(blob.download_as_text())


def test_upload_yields_one_mp4_per_rendition(tmp_path):
    """Every rendition in the manifest has a final H.264 MP4 at the preset size and the source's length."""
    client = storage.Client()
    work = client.bucket(WORK_BUCKET)
    done = _wait_for_done(work)

    source = tmp_path / "source.mp4"
    client.bucket(RAW_BUCKET).blob(source_key(JOB)).download_to_filename(str(source))
    source_duration = probe(source).duration
    manifest = Manifest.from_json(work.blob(manifest_key(JOB)).download_as_text())
    assert set(done["outputs"]) == set(manifest.renditions)

    for name in manifest.renditions:
        local = tmp_path / f"{name}.mp4"
        work.blob(final_key(JOB, name)).download_to_filename(str(local))
        info = probe(local)
        preset = by_name(name)
        assert (info.width, info.height) == (preset.width, preset.height), name
        assert info.video_codec == "h264", name
        assert info.duration == pytest.approx(source_duration, abs=DURATION_TOLERANCE_S), name
