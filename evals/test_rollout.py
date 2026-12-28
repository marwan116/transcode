"""L8: the rollout's decisions: when a canary passes, fails or waits, and what a rollback restores."""

import json
from argparse import Namespace

import pytest

import rollout
from rollout import PLACEHOLDER_IMAGE, rollback_flag, serving_revisions
from verify_rollout import MIN_REQUESTS, RevisionStats, digest_mismatches, judge

NEW_IMAGE = "us-central1-docker.pkg.dev/ops/transcode/api@sha256:bbb"
OLD_IMAGE = "us-central1-docker.pkg.dev/ops/transcode/api@sha256:aaa"
BASELINE = RevisionStats(requests=500, errors_5xx=1, p95_ms=200.0)


def stats(requests: int = 100, errors_5xx: int = 0, p95_ms: float = 210.0) -> RevisionStats:
    """A canary window; the defaults are healthy against BASELINE."""
    return RevisionStats(requests, errors_5xx, p95_ms)


@pytest.mark.parametrize(
    ("canary", "dead_letters", "healthy"),
    [
        (stats(), 0, True),
        (stats(errors_5xx=3), 0, False),  # 3% is over the 2% limit
        (stats(errors_5xx=2), 0, True),  # exactly 2% passes
        (stats(p95_ms=401.0), 0, False),  # just over 2x the baseline's 200 ms
        (stats(), 1, False),  # one new dead letter fails, however healthy the rest
        (stats(requests=MIN_REQUESTS - 1), 0, None),  # too little traffic: wait
        (stats(requests=0, p95_ms=None), 2, False),  # dead letters count even without traffic
    ],
)
def test_judge_applies_the_limits(canary: RevisionStats, dead_letters: int, healthy: bool | None):
    """Each limit fails a canary on its own; too little traffic is undecided, not a pass."""
    assert judge(canary, BASELINE, dead_letters).healthy is healthy


def test_serving_revisions_keeps_only_revisions_with_traffic():
    """A tag-only entry (0%, no revision serving) is not part of the split to restore."""
    service = {"status": {"traffic": [
        {"revisionName": "transcode-api-00007", "percent": 90},
        {"revisionName": "transcode-api-00008", "percent": 10, "tag": "canary"},
        {"revisionName": "transcode-api-00006", "tag": "old"},
    ]}}

    previous = serving_revisions(service)

    assert previous == {"transcode-api-00007": 90, "transcode-api-00008": 10}
    assert rollback_flag(previous) == "transcode-api-00007=90,transcode-api-00008=10"


def test_digest_mismatches_names_services_off_the_release():
    """Production must run the exact digest staging ran; a tag or another digest is a mismatch."""
    release = {"api": "sha256:aaa", "ui": "sha256:bbb", "worker": "sha256:ccc"}
    running = {
        "api": "us-central1-docker.pkg.dev/ops/transcode/api@sha256:aaa",
        "ui": "us-central1-docker.pkg.dev/ops/transcode/ui:latest",
    }

    problems = digest_mismatches(release, running)

    assert [line.split(":")[0] for line in problems] == ["ui", "worker"]


class FakeTarget:
    """Records gcloud calls for one service whose serving revision runs the given image."""

    def __init__(self, serving_image: str):
        self.serving_image = serving_image
        self.calls: list[tuple[str, ...]] = []

    def gcloud(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ("revisions", "describe"):
            return f"{self.serving_image}\n"
        if args[:2] == ("services", "describe"):
            return json.dumps({"status": {
                "latestCreatedRevisionName": "transcode-api-00002",
                "traffic": [{"revisionName": "transcode-api-00001", "percent": 100}],
            }})
        return ""


@pytest.mark.parametrize(
    ("serving_image", "canary_steps"),
    [
        (PLACEHOLDER_IMAGE, []),
        (f"{PLACEHOLDER_IMAGE}@sha256:abc", []),
        (OLD_IMAGE, [10, 50]),
    ],
)
def test_only_a_service_on_the_placeholder_skips_the_canary(monkeypatch, serving_image: str, canary_steps: list[int]):
    """A first release goes straight to 100%; a later one is checked at every step on the way."""
    target = FakeTarget(serving_image)
    checked = []
    monkeypatch.setattr(rollout, "canary_is_healthy", lambda *args: checked.append(args) or True)

    assert rollout.roll_service(target, "api", NEW_IMAGE, Namespace(steps=[10, 50]))

    traffic = [call[3:] for call in target.calls if call[:2] == ("services", "update-traffic")]
    assert traffic == [("--to-tags", f"canary={p}") for p in canary_steps] + [("--to-latest",)]
    assert len(checked) == len(canary_steps)
