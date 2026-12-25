# Eval plan

Evals define what "working" means. Each layer has a gate, a status, and a place in the repo. A layer is implemented when its tests run in local pytest.

## Layers

| Layer | Checks | Test file | Status |
|---|---|---|---|
| L1 contracts | keys, presets, message round-trips, status transitions, percent | `evals/test_contracts.py`, `evals/test_status.py` | implemented |
| L2 media | segments cover source and cut on keyframes; each rendition matches its preset | `evals/test_split.py`, `evals/test_renditions.py` | implemented |
| L3 pipeline | local run yields one MP4 per rendition at source length | `evals/test_pipeline.py` | implemented |
| L4 API and security | auth required; ownership returns 404; limits return 429 with Retry-After; signed policy limits | `evals/api/` | planned, phase 2 |
| L5 failure injection | duplicate delivery is idempotent; killed worker is redelivered; poison input reaches the DLQ | `evals/failure/` | planned, phase 2 |
| L6 UI end-to-end | sign in, upload, poll to DONE; polling stops only at a terminal state | `evals/ui/` (Playwright) | planned, phase 2 |
| L7 load | job p95 completion time; tasks/s per instance; gateway and API latency under burst | `evals/load/locustfile.py` | planned, phase 3 |
| L8 delivery | lock is current; each service imports alone; affected-service mapping; image contents; contract fixtures still read; prod digest = staging digest | `evals/test_packaging.py`, `evals/test_affected.py`, `evals/test_image.py`, `evals/test_contract_compat.py`, `evals/test_rollout.py` | local evals pass; release checks not run yet, [Stage 5](../05-delivery.md) |

## Status diagram

```
         L1  ████████████████  implemented   contracts, status, percent
         L2  ████████████████  implemented   media checks
         L3  ████████████████  implemented   local pipeline
         L4  ░░░░░░░░░░░░░░░░  planned       API, security, limits
         L5  ░░░░░░░░░░░░░░░░  planned       failure injection
         L6  ░░░░░░░░░░░░░░░░  planned       UI end-to-end
         L7  ░░░░░░░░░░░░░░░░  planned       load
         L8  ████████░░░░░░░░  partial       delivery
```

## Pass criteria

- **L1–L3:** all tests pass on the synthetic fixture (30 s, 1920×1080, keyframe every 2 s).
- **L4:** every request without a valid token is `401`. A user never sees another user's job (`404`). Limits return `429` with `Retry-After`. Signed policies refuse files over 2 GiB and content types that aren't `video/*`.
- **L5:** after any injected fault, every job reaches `DONE` or `FAILED` with the right error, and no output is duplicated.
- **L6:** the UI reaches `DONE` in the emulator, and its progress never goes backwards.
- **L7 (initial targets, revise after the first run):**
  - p95 time from upload to `DONE` under 3× source duration for a 10-minute source.
  - Worker throughput recorded per instance.
  - API and gateway p95 under 300 ms at the agreed user load.
  - Zero lost jobs at steady load.

## Running

```bash
uv run pytest              # L1–L3
uv run pytest -m slow      # L3 only, the full-length pipeline
```

## Load testing (phase 3)

Locust drives three paths:

1. **Gateway and API:** many simulated users create jobs and poll. Measures API latency, rate-limit behaviour, and Firestore write rate.
2. **Worker:** publish N synthetic `TranscodeTask` messages to the topic. Measures tasks/s and instance scale-out, with no splitter in the loop.
3. **Abuse:** one user floods job creation. Checks that the 429s hold and other users stay fast.

Load tests run against a throwaway GCP project, then the project is torn down.

## Visualizations

Each component has a visual page: system map with that component highlighted, its sequence diagram, interfaces, failure modes and eval status. Pages are generated from the repo by `docs/visuals/build.py`. The overview links to each one.
