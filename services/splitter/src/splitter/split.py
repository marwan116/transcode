"""Cut a source video into fixed-length segments without re-encoding.

Cuts land on the first keyframe at or after each boundary, so a segment can
run up to one keyframe interval longer than segment_seconds. Sources need
regular keyframes; the splitter does not force them.
"""

import subprocess
from pathlib import Path

SEGMENT_SECONDS = 10


def split_source(source: Path, out_dir: Path, segment_seconds: int = SEGMENT_SECONDS) -> list[Path]:
    """Write segments as out_dir/00000.ts, 00001.ts, ... and return them in order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source),
            "-map", "0", "-c", "copy",
            "-f", "segment",
            "-segment_time", str(segment_seconds),
            "-reset_timestamps", "1",
            str(out_dir / "%05d.ts"),
        ],
        check=True,
    )
    return sorted(out_dir.glob("*.ts"))
