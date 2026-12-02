"""Transcode one source segment to one rendition with ffmpeg.

Output is MPEG-TS so segments can be joined later by stream copy. Video is
scaled to fit the preset frame and padded to fill it, so aspect ratio holds.
"""

import subprocess
from pathlib import Path

from contracts.presets import Rendition


class TranscodeError(RuntimeError):
    """ffmpeg failed or ran past its timeout. The task is worth retrying."""


def transcode_segment(src: Path, rendition: Rendition, dst: Path, timeout: float | None = None) -> Path:
    """Write dst as an H.264/AAC MPEG-TS segment at the rendition's size and bitrate."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fit = (
        f"scale={rendition.width}:{rendition.height}:force_original_aspect_ratio=decrease,"
        f"pad={rendition.width}:{rendition.height}:(ow-iw)/2:(oh-ih)/2"
    )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-vf", fit,
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", rendition.video_bitrate,
        "-c:a", "aac", "-b:a", rendition.audio_bitrate,
        "-f", "mpegts",
        str(dst),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=timeout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise TranscodeError(f"ffmpeg failed for {src.name}: {exc}") from exc
    return dst
