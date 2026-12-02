"""Join ordered MPEG-TS segments of one rendition into a single MP4.

Uses the concat demuxer with stream copy, so nothing is re-encoded here.
The AAC bitstream filter converts ADTS framing to the form MP4 expects.
"""

import subprocess
from pathlib import Path


def concat_segments(segments: list[Path], dst: Path) -> Path:
    """Write dst from segments in the given order and return dst."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    list_file = dst.with_suffix(".txt")
    list_file.write_text("".join(f"file '{p.resolve()}'\n" for p in segments))
    try:
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(list_file),
                "-c", "copy",
                "-bsf:a", "aac_adtstoasc",
                str(dst),
            ],
            check=True,
        )
    finally:
        list_file.unlink(missing_ok=True)
    return dst
