"""Rollout checks: is a new Cloud Run revision healthy, and does production run what staging ran.

Usage:
  verify_rollout.py check --project P --region R --service transcode-api --revision NEW \
      --baseline OLD [--window 600] [--dead-letter SUBSCRIPTION ...]
  verify_rollout.py digests --project P --region R --release release.json   (format: scripts/rollout.py)

check waits one window, reads the revision's metrics from Cloud Monitoring and exits non-zero
when a limit below is crossed. With too little traffic to judge, it waits up to MAX_WINDOWS
windows, then passes with a warning: on a quiet service no traffic is no evidence of harm.
The limits are first guesses, to be tuned after the first releases (docs/stages/05-delivery/cd.md).
"""

import argparse
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

MAX_5XX_RATIO = 0.02  # server errors over all requests to the new revision
MAX_P95_RATIO = 2.0  # new revision's p95 latency over the baseline's
MIN_REQUESTS = 20  # fewer than this in a window is too little to judge
MAX_WINDOWS = 3
MONITORING = "https://monitoring.googleapis.com/v3/projects/{project}/timeSeries"


@dataclass(frozen=True)
class RevisionStats:
    requests: int
    errors_5xx: int
    p95_ms: float | None  # None when the revision served nothing in the window


@dataclass(frozen=True)
class Verdict:
    healthy: bool | None  # None: too little traffic to judge
    reason: str


def judge(new: RevisionStats, baseline: RevisionStats, dead_letter_increase: int) -> Verdict:
    """Compare a canary window against the limits; dead letters count even with little traffic."""
    if dead_letter_increase > 0:
        return Verdict(False, f"dead-letter backlog grew by {dead_letter_increase}")
    if new.requests < MIN_REQUESTS:
        return Verdict(None, f"only {new.requests} requests (need {MIN_REQUESTS})")
    ratio = new.errors_5xx / new.requests
    if ratio > MAX_5XX_RATIO:
        return Verdict(False, f"5xx ratio {ratio:.1%} over {MAX_5XX_RATIO:.0%}")
    if new.p95_ms and baseline.p95_ms and new.p95_ms > MAX_P95_RATIO * baseline.p95_ms:
        return Verdict(False, f"p95 {new.p95_ms:.0f} ms over {MAX_P95_RATIO}x baseline {baseline.p95_ms:.0f} ms")
    return Verdict(True, f"{new.requests} requests, 5xx {ratio:.1%}, p95 {new.p95_ms or 0:.0f} ms")


def digest_mismatches(release: dict[str, str], running: dict[str, str]) -> list[str]:
    """Services whose running image isn't the released digest; release maps service -> digest."""
    return [
        f"{service}: runs {running.get(service, 'nothing')}, released {digest}"
        for service, digest in release.items()
        if not running.get(service, "").endswith(f"@{digest}")
    ]


class Monitoring:
    """Reads Cloud Run and Pub/Sub metrics for one project over the Monitoring REST API."""

    def __init__(self, project: str):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.session = AuthorizedSession(credentials)
        self.url = MONITORING.format(project=project)

    def revision_stats(self, service: str, revision: str, window: timedelta) -> RevisionStats:
        """Requests, 5xx responses and p95 latency of one revision over the last window."""
        where = (f'resource.type="cloud_run_revision" AND resource.labels.service_name="{service}" '
                 f'AND resource.labels.revision_name="{revision}"')
        by_class = self._query(f'metric.type="run.googleapis.com/request_count" AND {where}', window,
                               "ALIGN_DELTA", "REDUCE_SUM", "metric.labels.response_code_class")
        p95 = self._query(f'metric.type="run.googleapis.com/request_latencies" AND {where}', window,
                          "ALIGN_DELTA", "REDUCE_PERCENTILE_95")
        counts = {series["metric"]["labels"].get("response_code_class", ""): _total(series) for series in by_class}
        latencies = [_total(series) for series in p95]
        return RevisionStats(int(sum(counts.values())), int(counts.get("5xx", 0)), latencies[0] if latencies else None)

    def dead_letters(self, subscriptions: list[str]) -> int:
        """Messages waiting in the dead-letter subscriptions, at their latest sample."""
        if not subscriptions:
            return 0
        names = " OR ".join(f'resource.labels.subscription_id="{s}"' for s in subscriptions)
        series = self._query(f'metric.type="pubsub.googleapis.com/subscription/num_undelivered_messages" '
                             f'AND ({names})', timedelta(minutes=5), "ALIGN_MAX", "REDUCE_SUM")
        return int(_latest(series[0])) if series else 0

    def _query(self, metric_filter: str, window: timedelta, aligner: str, reducer: str,
               group_by: str | None = None) -> list[dict]:
        end = datetime.now(UTC)
        params = {
            "filter": metric_filter,
            "interval.startTime": (end - window).isoformat(),
            "interval.endTime": end.isoformat(),
            "aggregation.alignmentPeriod": f"{int(window.total_seconds())}s",
            "aggregation.perSeriesAligner": aligner,
            "aggregation.crossSeriesReducer": reducer,
        }
        if group_by:
            params["aggregation.groupByFields"] = group_by
        response = self.session.get(self.url, params=params)
        response.raise_for_status()
        return response.json().get("timeSeries", [])


def _value(point: dict) -> float:
    value = point["value"]
    return float(value.get("int64Value", value.get("doubleValue", 0)))


def _total(series: dict) -> float:
    return sum(_value(point) for point in series.get("points", []))


def _latest(series: dict) -> float:
    points = series.get("points", [])
    return _value(points[0]) if points else 0.0  # the API lists newest first


def check(args: argparse.Namespace) -> int:
    """Wait a window, judge it, and repeat while there is too little traffic."""
    monitoring = Monitoring(args.project)
    window = timedelta(seconds=args.window)
    before = monitoring.dead_letters(args.dead_letter)
    for attempt in range(1, MAX_WINDOWS + 1):
        time.sleep(args.window)
        verdict = judge(
            monitoring.revision_stats(args.service, args.revision, window),
            monitoring.revision_stats(args.service, args.baseline, window),
            monitoring.dead_letters(args.dead_letter) - before,
        )
        print(f"{args.service} {args.revision} window {attempt}: {verdict.reason}")
        if verdict.healthy is not None:
            return 0 if verdict.healthy else 1
    print(f"warning: {args.service} saw too little traffic to judge; passing", file=sys.stderr)
    return 0


def digests(args: argparse.Namespace) -> int:
    """Exit non-zero unless every released service runs its released digest."""
    with open(args.release) as f:
        release = json.load(f)["images"]
    running = {service: _running_image(args, service) for service in release}
    problems = digest_mismatches(release, running)
    for line in problems:
        print(f"digest mismatch: {line}", file=sys.stderr)
    return 1 if problems else 0


def _running_image(args: argparse.Namespace, service: str) -> str:
    return subprocess.run(
        ["gcloud", "run", "services", "describe", f"transcode-{service}", "--project", args.project,
         "--region", args.region, "--format", "value(spec.template.spec.containers[0].image)"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "digests"):
        command = commands.add_parser(name)
        command.add_argument("--project", required=True)
        command.add_argument("--region", required=True)
    commands.choices["check"].add_argument("--service", required=True, help="e.g. transcode-api")
    commands.choices["check"].add_argument("--revision", required=True)
    commands.choices["check"].add_argument("--baseline", required=True, help="the revision being replaced")
    commands.choices["check"].add_argument("--window", type=int, default=600, help="seconds per window")
    commands.choices["check"].add_argument("--dead-letter", action="append", default=[])
    commands.choices["digests"].add_argument("--release", required=True, help="release.json")
    return parser.parse_args(argv)


if __name__ == "__main__":
    arguments = parse_args(sys.argv[1:])
    sys.exit(check(arguments) if arguments.command == "check" else digests(arguments))
