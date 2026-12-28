# Stages

The system is built in stages. Each stage ends with a working, testable system, and each has its own spec, runbook, evals, and visual page. Nothing from a later stage is deployed before the earlier one passes its gate.

| Stage | Adds | Gate | Status |
|---|---|---|---|
| 0. Local | Transcode logic, splitter, finalizer, contracts, local runner | L1–L3 pass locally | done |
| 1. MVP | Worker on Cloud Run, fed by Pub/Sub push, with Terraform | worker app evals pass; `make verify` passes on a deployed stack | done (gate passed 2026-12-05, job `j-1796524480`, image `ec97724`) |
| 2. Pipeline | Splitter on Eventarc, finalizer, outputs in GCS | an uploaded file produces an MP4 per rendition | done (gate passed 2026-12-06 on the Stage 3 stack): [02-pipeline.md](02-pipeline.md) |
| 3. Jobs | API and Firestore state, progress counter | progress reaches 100% and matches the task count | done (gate passed 2026-12-06, job `j-09f2aaad68ecedb9`, image `82dc9db`): [03-jobs.md](03-jobs.md) |
| 4. Public | Gateway with Firebase auth, UI, per-user limits | L4 and L6 evals pass | design: [04-public.md](04-public.md) |
| 5. Delivery | uv workspace, per-service images, staging and production, CI/CD with canary rollout, pinned upgrades | P1–P7 gates in the stage doc | in progress: [05-delivery.md](05-delivery.md) |
| 6. Scale | Load tests, failure injection, against staging | L5 and L7 targets met | planned |

## Working rules

- Design first: write the stage doc and its evals before the code.
- A component's `SPEC.md` describes only built code, and changes in the same commit as that code. Design no stage has taken yet lives in [target/](target/).
- Infrastructure changes go through Terraform only. No console clicks.
- Every stage produces a visual page (`docs/visuals/build.py`) and a commit per logical change.
- Tear the stack down at the end of a session: `make teardown`.
