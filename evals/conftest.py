"""Shared fixtures: a synthetic source video, with ffmpeg from static-ffmpeg on PATH."""

import subprocess
from pathlib import Path

import pytest
import static_ffmpeg

static_ffmpeg.add_paths()

SOURCE_SECONDS = 30
FPS = 25
KEYINT_FRAMES = 50  # 2 s at 25 fps: the splitter cuts on these keyframes


@pytest.fixture(scope="session")
def source_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write a 30 s 1920×1080 test pattern with a 2 s keyframe interval and a sine tone."""
    out = tmp_path_factory.mktemp("source") / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate={FPS}:duration={SOURCE_SECONDS}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={SOURCE_SECONDS}",
            "-c:v", "libx264", "-preset", "veryfast",
            "-g", str(KEYINT_FRAMES), "-keyint_min", str(KEYINT_FRAMES), "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "128k",
            str(out),
        ],
        check=True,
    )
    return out
