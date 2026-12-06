"""Upload a synthetic test video as a new job: it lands at {job}/source.mp4 in the raw bucket.

The upload is all this script does. Eventarc then starts the splitter, and the
rest of the pipeline runs in the cloud. The job ID is chosen here, before the
upload, so it can be printed for polling.

Usage:
  python scripts/upload.py --project P --bucket RAW_BUCKET [--job ID] [--seconds 30]
Prints the job ID. Then check the outputs with:
  make verify JOB=ID
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "libs/contracts/src"))

import static_ffmpeg  # noqa: E402
from google.cloud import storage  # noqa: E402

from contracts.paths import source_key  # noqa: E402


def make_fixture(path: Path, seconds: int) -> None:
    """Write a 1080p test-pattern video with a tone and a keyframe every 2 s, so the splitter can cut it."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=25:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-c:v", "libx264", "-preset", "veryfast", "-g", "50", "-keyint_min", "50", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "128k", str(path),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--bucket", required=True, help="raw bucket created by the infrastructure")
    parser.add_argument("--job", default=None, help="job ID; defaults to j-<unix time>")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()

    static_ffmpeg.add_paths()
    job = args.job or f"j-{int(time.time())}"
    bucket = storage.Client(project=args.project).bucket(args.bucket)

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.mp4"
        make_fixture(source, args.seconds)
        bucket.blob(source_key(job)).upload_from_filename(str(source), content_type="video/mp4")
    print(f"uploaded gs://{args.bucket}/{source_key(job)}", file=sys.stderr)
    print(job)


if __name__ == "__main__":
    main()
