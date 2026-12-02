"""Run the transcode pipeline on one machine, with no GCP.

Same steps as the cloud flow: split the source, fan out one task per
(rendition, segment), then join each rendition. The L3 eval calls run_pipeline.

Usage: python scripts/run_local.py INPUT.mp4 --work DIR [--workers N]
"""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import static_ffmpeg

# Service packages live under services/*/src and libs/*/src; add them before importing.
ROOT = Path(__file__).resolve().parents[1]
for src in ("libs/contracts/src", "services/splitter/src", "services/worker/src", "services/finalizer/src"):
    sys.path.insert(0, str(ROOT / src))

from contracts.messages import TranscodeTask  # noqa: E402
from contracts.paths import final_key, rendition_segment_key  # noqa: E402
from contracts.presets import RENDITIONS, by_name  # noqa: E402
from finalizer.concat import concat_segments  # noqa: E402
from splitter.split import split_source  # noqa: E402
from worker.transcode import transcode_segment  # noqa: E402


def run_pipeline(source: Path, work: Path, job_id: str = "local", workers: int = 4) -> dict[str, Path]:
    """Transcode source into every preset and return the final MP4 path per rendition."""
    segments = split_source(source, work / job_id / "segments")
    tasks = [
        TranscodeTask(job_id, rendition.name, index)
        for rendition in RENDITIONS
        for index in range(len(segments))
    ]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda task: _run_task(task, segments, work), tasks))
    return {
        rendition.name: _join_rendition(job_id, rendition.name, len(segments), work)
        for rendition in RENDITIONS
    }


def _run_task(task: TranscodeTask, segments: list[Path], work: Path) -> Path:
    dst = work / rendition_segment_key(task.job_id, task.rendition, task.segment_index)
    return transcode_segment(segments[task.segment_index], by_name(task.rendition), dst)


def _join_rendition(job_id: str, rendition: str, count: int, work: Path) -> Path:
    parts = [work / rendition_segment_key(job_id, rendition, i) for i in range(count)]
    return concat_segments(parts, work / final_key(job_id, rendition))


def main() -> None:
    static_ffmpeg.add_paths()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    outputs = run_pipeline(args.source, args.work, workers=args.workers)
    for name, path in outputs.items():
        print(f"{name}: {path}")


if __name__ == "__main__":
    main()
