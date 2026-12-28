"""L8: each built service image meets the rules in evals/image_probe.py.

Runs only with docker on PATH and TRANSCODE_IMAGE_<SERVICE> set to a built image, e.g.
TRANSCODE_IMAGE_API=us-central1-docker.pkg.dev/PROJECT/transcode/api:SHA (CI sets these).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from affected import SERVICES

PROBE = Path(__file__).with_name("image_probe.py")
WEB_SERVICES = {"api", "ui"}

pytestmark = pytest.mark.image


@pytest.mark.parametrize("service", SERVICES)
def test_image_meets_runtime_rules(service: str):
    """The image loads its code from site-packages, ships no source tree or uv, has ffmpeg
    only on the media base, and runs as uid 1000."""
    image = os.environ.get(f"TRANSCODE_IMAGE_{service.upper()}")
    if not image or shutil.which("docker") is None:
        pytest.skip(f"needs docker and TRANSCODE_IMAGE_{service.upper()}")
    target = "web-final" if service in WEB_SERVICES else "media-final"

    result = subprocess.run(
        ["docker", "run", "--rm", "-i", "--entrypoint", "python", image, "-I", "-", service, target],
        stdin=PROBE.open(), capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
