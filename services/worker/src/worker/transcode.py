"""Transcode one source segment to one rendition with ffmpeg.

Output is MPEG-TS so segments can be joined later by stream copy. Video is
scaled to fit the preset frame and padded to fill it, so aspect ratio holds.
"""

import subprocess
from pathlib import Path

from contracts.presets import Rendition


def transcode_segment(src: Path, rendition: Rendition, dst: Path) -> Path:
    """Write dst as an H.264/AAC MPEG-TS segment at the rendition's size and bitrate."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fit = (
        f"scale={rendition.width}:{rendition.height}:force_original_aspect_ratio=decrease,"
        f"pad={rendition.width}:{rendition.height}:(ow-iw)/2:(oh-ih)/2"
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(src),
            "-vf", fit,
            "-c:v", "libx264", "-preset", "veryfast", "-b:v", rendition.video_bitrate,
            "-c:a", "aac", "-b:a", rendition.audio_bitrate,
            "-f", "mpegts",
            str(dst),
        ],
        check=True,
    )
    return dst
