"""Rendition presets: the fixed output ladder shared by worker and evals.

Sizes are even so libx264 accepts them. Bitrates are passed to ffmpeg as-is.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rendition:
    name: str
    width: int
    height: int
    video_bitrate: str
    audio_bitrate: str = "128k"


RENDITIONS: tuple[Rendition, ...] = (
    Rendition("1080p", 1920, 1080, "5M"),
    Rendition("720p", 1280, 720, "2500k"),
    Rendition("480p", 854, 480, "1M"),
)


def by_name(name: str) -> Rendition:
    """Return the preset with this name, or raise KeyError for unknown names."""
    for rendition in RENDITIONS:
        if rendition.name == name:
            return rendition
    raise KeyError(f"unknown rendition: {name}")
