"""Publish one test job to the MVP stack: upload its segments, then publish one task per (rendition, segment).

The MVP has no splitter yet, so this script plays the splitter's role. It makes
a synthetic source, cuts it locally, uploads the segments to the work bucket,
and publishes the tasks to the topic.

Usage:
  python scripts/mvp_publish.py --project P --bucket B --topic T [--job ID] [--seconds 30]
Prints the job ID. Then check outputs with:
  TRANSCODE_WORK_BUCKET=B TRANSCODE_JOB_ID=ID uv run pytest -m cloud
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for src in ("libs/contracts/src", "services/splitter/src"):
    sys.path.insert(0, str(ROOT / src))

import static_ffmpeg  # noqa: E402
from google.cloud import pubsub_v1, storage  # noqa: E402

from contracts.messages import TranscodeTask  # noqa: E402
from contracts.paths import segment_key  # noqa: E402
from contracts.presets import RENDITIONS  # noqa: E402
from splitter.split import split_source  # noqa: E402


def make_fixture(path: Path, seconds: int) -> None:
    """Write a test-pattern video with a keyframe every 2 s, so the splitter can cut it."""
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
    parser.add_argument("--bucket", required=True, help="work bucket created by Terraform")
    parser.add_argument("--topic", required=True, help="tasks topic created by Terraform")
    parser.add_argument("--job", default=None, help="job ID; defaults to a timestamp")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()

    static_ffmpeg.add_paths()
    job = args.job or f"j-{int(time.time())}"
    blobs = storage.Client(project=args.project).bucket(args.bucket)

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.mp4"
        make_fixture(source, args.seconds)
        segments = split_source(source, Path(tmp) / "segments")
        for index, segment in enumerate(segments):
            blobs.blob(segment_key(job, index)).upload_from_filename(str(segment))
        print(f"uploaded {len(segments)} segments for {job}")

    publisher = pubsub_v1.PublisherClient()
    topic = publisher.topic_path(args.project, args.topic)
    futures = [
        publisher.publish(topic, TranscodeTask(job, rendition.name, index).to_json().encode())
        for rendition in RENDITIONS
        for index in range(len(segments))
    ]
    for future in futures:
        future.result()
    print(f"published {len(futures)} tasks")
    print(job)


if __name__ == "__main__":
    main()
