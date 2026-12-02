"""ffprobe wrapper that returns the stream facts the evals assert on."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MediaInfo:
    width: int | None
    height: int | None
    video_codec: str | None
    has_audio: bool
    duration: float


def probe(path: Path) -> MediaInfo:
    """Return size, video codec, audio presence and video duration of a media file.

    Duration comes from the video stream, not the container. MPEG-TS adds a
    start offset of about 1.4 s to each file, which the container duration includes.
    """
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(raw)
    streams = data["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    duration = float(video["duration"]) if video else float(data["format"]["duration"])
    return MediaInfo(
        width=video and video["width"],
        height=video and video["height"],
        video_codec=video and video["codec_name"],
        has_audio=any(s["codec_type"] == "audio" for s in streams),
        duration=duration,
    )
