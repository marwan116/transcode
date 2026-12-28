"""Roll released images into Cloud Run: all at once (staging) or in canary steps (production).

Usage:
  rollout.py --project P --region R --release release.json [--steps 10,50] [--window 600]
      [--dead-letter SUBSCRIPTION ...]

release.json maps each service to its digest and the registry it came from:
  {"registry": "REGION-docker.pkg.dev/OPS/transcode", "images": {"worker": "sha256:…", …}}
Services roll in deploy order, consumers first. With --steps, each service goes 0% -> each step
-> 100%, checked by verify_rollout.py at every step. A failed check sends the traffic back to the
revisions that served before, stops the release and exits non-zero. Nothing is rebuilt.
A service still on Terraform's placeholder image goes straight to 100%: there is no earlier
release to compare with or roll back to.
"""

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from affected import SERVICES  # noqa: E402

CANARY_TAG = "canary"
PLACEHOLDER_IMAGE = "us-docker.pkg.dev/cloudrun/container/hello"  # local.image in infra/apis.tf


@dataclass(frozen=True)
class Target:
    project: str
    region: str

    def gcloud(self, *args: str) -> str:
        """Run a gcloud run command against this project and region; return its stdout."""
        command = ["gcloud", "run", *args, "--project", self.project, "--region", self.region, "--quiet"]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def serving_revisions(service_json: dict) -> dict[str, int]:
    """Revision -> percent for every revision serving traffic now."""
    return {
        entry["revisionName"]: entry["percent"]
        for entry in service_json.get("status", {}).get("traffic", [])
        if entry.get("percent") and entry.get("revisionName")
    }


def rollback_flag(previous: dict[str, int]) -> str:
    """The --to-revisions value that restores a traffic split."""
    return ",".join(f"{revision}={percent}" for revision, percent in previous.items())


def is_placeholder(image: str) -> bool:
    """True for Terraform's first image, with or without a tag or digest."""
    return image.split("@")[0].split(":")[0] == PLACEHOLDER_IMAGE


def revision_image(target: Target, revision: str) -> str:
    return target.gcloud("revisions", "describe", revision, "--format", "value(spec.containers[0].image)").strip()


def describe(target: Target, name: str) -> dict:
    return json.loads(target.gcloud("services", "describe", name, "--format", "json"))


def roll_service(target: Target, service: str, image: str, args: argparse.Namespace) -> bool:
    """Deploy one service's image, through each canary step; True when it reaches 100%."""
    name = f"transcode-{service}"
    if not args.steps:
        target.gcloud("deploy", name, "--image", image)
        return True
    previous = serving_revisions(describe(target, name))
    baseline = max(previous, key=lambda r: previous[r])  # the revision serving the most traffic
    if is_placeholder(revision_image(target, baseline)):
        print(f"{name}: first release, no canary")
        target.gcloud("deploy", name, "--image", image)
        target.gcloud("services", "update-traffic", name, "--to-latest")
        return True
    target.gcloud("deploy", name, "--image", image, "--no-traffic", "--tag", CANARY_TAG)
    revision = describe(target, name)["status"]["latestCreatedRevisionName"]
    for percent in args.steps:
        target.gcloud("services", "update-traffic", name, "--to-tags", f"{CANARY_TAG}={percent}")
        if not canary_is_healthy(target, name, revision, baseline, args):
            target.gcloud("services", "update-traffic", name, "--to-revisions", rollback_flag(previous))
            print(f"{name}: rolled back to {rollback_flag(previous)}", file=sys.stderr)
            return False
    target.gcloud("services", "update-traffic", name, "--to-latest")
    return True


def canary_is_healthy(target: Target, name: str, revision: str, baseline: str, args: argparse.Namespace) -> bool:
    check = [sys.executable, str(Path(__file__).with_name("verify_rollout.py")), "check",
             "--project", target.project, "--region", target.region, "--service", name,
             "--revision", revision, "--baseline", baseline, "--window", str(args.window)]
    for subscription in args.dead_letter:
        check += ["--dead-letter", subscription]
    return subprocess.run(check).returncode == 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--steps", type=lambda s: [int(p) for p in s.split(",") if p], default=[],
                        help="canary percents, e.g. 10,50; empty deploys at 100%%")
    parser.add_argument("--window", type=int, default=600, help="seconds per check window")
    parser.add_argument("--dead-letter", action="append", default=[])
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    release = json.loads(Path(args.release).read_text())
    target = Target(args.project, args.region)
    for service in (s for s in SERVICES if s in release["images"]):
        image = f"{release['registry']}/{service}@{release['images'][service]}"
        print(f"{service}: rolling out {image}")
        if not roll_service(target, service, image, args):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
