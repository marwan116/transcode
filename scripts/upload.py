"""Create a job as a fresh test user and upload a synthetic test video with its signed policy.

The upload is all this script does. Eventarc then starts the splitter, and the
rest of the pipeline runs in the cloud. The job belongs to a new test user
(scripts/users.py), so earlier runs never count against its limits.

Usage:
  python scripts/upload.py --gateway URL --api-key KEY --evals-sa EMAIL [--seconds 30]
Prints JOB=… OWNER=…; pass both to make verify.
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import static_ffmpeg  # noqa: E402

from api_client import ApiClient, upload_with_policy  # noqa: E402
from users import id_token, new_uid  # noqa: E402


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
    parser.add_argument("--gateway", required=True, help="API Gateway base URL (the gateway_url output)")
    parser.add_argument("--api-key", required=True, help="the web_api_key output")
    parser.add_argument("--evals-sa", required=True, help="the evals_service_account output")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()

    static_ffmpeg.add_paths()
    owner = new_uid()
    token = id_token(owner, api_key=args.api_key, signer_email=args.evals_sa)
    job = ApiClient(args.gateway, token).create_job()

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.mp4"
        make_fixture(source, args.seconds)
        response = upload_with_policy(job["upload"], source, "video/mp4")
    response.raise_for_status()
    print(f"uploaded {job['upload']['fields']['key']} for job {job['job_id']} as {owner}", file=sys.stderr)
    print(f"JOB={job['job_id']} OWNER={owner}")


if __name__ == "__main__":
    main()
