"""MVP cloud eval: every task of a published job lands as a correct segment in the work bucket.

Needs a deployed stack. Publish a job first, then run:
  TRANSCODE_WORK_BUCKET=B TRANSCODE_JOB_ID=ID uv run pytest -m cloud
"""

import os
import time
from pathlib import Path

import pytest
from google.cloud import storage

from contracts.paths import rendition_segment_key, segment_key
from contracts.presets import RENDITIONS
from evals.probe import probe

BUCKET = os.environ.get("TRANSCODE_WORK_BUCKET", "")
JOB = os.environ.get("TRANSCODE_JOB_ID", "")
TIMEOUT_S = 600
POLL_S = 10

pytestmark = [
    pytest.mark.cloud,
    pytest.mark.skipif(not (BUCKET and JOB), reason="set TRANSCODE_WORK_BUCKET and TRANSCODE_JOB_ID"),
]


def _count_segments(bucket) -> int:
    return len(list(bucket.list_blobs(prefix=f"{JOB}/segments/")))


def _wait_for_outputs(bucket, expected: int) -> None:
    """Poll until the bucket holds the expected number of rendition segments, or fail at the timeout."""
    deadline = time.monotonic() + TIMEOUT_S
    while True:
        produced = sum(
            1 for blob in bucket.list_blobs(prefix=f"{JOB}/")
            if "/segments/" not in blob.name and "/final/" not in blob.name
        )
        if produced >= expected:
            return
        if time.monotonic() > deadline:
            pytest.fail(f"only {produced} of {expected} rendition segments after {TIMEOUT_S} s")
        time.sleep(POLL_S)


def test_every_rendition_segment_matches_its_preset(tmp_path):
    """Each rendition of each segment exists in the bucket with the preset's size and H.264 video."""
    bucket = storage.Client().bucket(BUCKET)
    count = _count_segments(bucket)
    assert count > 0, f"no source segments under {JOB}/segments/"
    _wait_for_outputs(bucket, expected=count * len(RENDITIONS))

    for rendition in RENDITIONS:
        for index in range(count):
            local = tmp_path / f"{rendition.name}-{index:05d}.ts"
            bucket.blob(rendition_segment_key(JOB, rendition.name, index)).download_to_filename(str(local))
            info = probe(Path(local))
            assert (info.width, info.height) == (rendition.width, rendition.height), (rendition.name, index)
            assert info.video_codec == "h264", (rendition.name, index)
