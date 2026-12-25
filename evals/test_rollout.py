"""L8: the rollout's decisions: when a canary passes, fails or waits, and what a rollback restores."""

import pytest

from rollout import rollback_flag, serving_revisions
from verify_rollout import MIN_REQUESTS, RevisionStats, digest_mismatches, judge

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
