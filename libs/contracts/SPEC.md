# Contracts

The shared vocabulary of the system. Every service imports these definitions, so names, formats and rules can't drift apart. Changing one changes what every service agrees on, so treat it as a breaking change.

## Rendition presets

Every job produces three renditions:

| Name | Size | Video | Audio |
|---|---|---|---|
| `1080p` | 1920×1080 | 5 Mb/s | 128 kb/s |
| `720p` | 1280×720 | 2.5 Mb/s | 128 kb/s |
| `480p` | 854×480 | 1 Mb/s | 128 kb/s |

Looking up an unknown name is an error.

## Job lifecycle

```
AWAITING_UPLOAD → SPLITTING → TRANSCODING → FINALIZING → DONE
        any step before DONE can go to FAILED
```

- A job only moves forward one step, or to `FAILED`. `DONE` and `FAILED` are final.
- Moving to a status the job has already reached is a no-op. That's what makes redelivered events safe (`reached`).
- Progress is `tasks_done` out of `tasks_total`. `percent` stays at 99 or below until the job is `DONE`, so a job never looks finished early.

## The job record

A job has an ID (`j-` and 16 random hex characters), an owner (the signed-in user's ID), a status, timestamps, its task counts, its outputs once `DONE`, and an error (`not_video` or `source_missing`) if it failed.

## Limits

Each person may start 5 jobs an hour and 20 a day, and have 2 active at once. A job is active while it's being split, transcoded or finalized, or while it waits for an upload whose 15-minute policy is still valid. `check` looks at the owner's jobs from the last day and returns why a new job is refused, with how long to wait when that's known, or nothing. So a job stuck mid-pipeline stops counting after a day.

## Messages

Pub/Sub bodies are JSON:

- `TranscodeTask` `{job_id, rendition, segment_index}`: one unit of work, from the splitter to a worker. Its `task_id` (`{rendition}-{index:05d}`) stays the same across redeliveries, which is how it gets counted once.
- `FinalizeJob` `{job_id}`: "every task is done", from a worker to the finalizer. It may arrive more than once.

Readers ignore fields they don't know, so a release can add an optional field while the previous release is still running. Each shape the previous release writes is kept in `evals/fixtures/messages/`, and `evals/test_contract_compat.py` checks that the current code still reads it ([cd.md](../../docs/stages/05-delivery/cd.md#contract-compatibility)).

## Storage layout

The upload lands in the raw bucket at `{job}/source.mp4`; that's the only name that starts a job. Everything else lives in the work bucket under `{job}/`:

```
segments/{index:05d}.ts       cut from the source
manifest.json                 segment count and renditions, written before any task
tasks.published               marker: the job's tasks are all out
{rendition}/{index:05d}.ts    transcoded segment
final/{rendition}.mp4         joined output
final/done.json               marker and output list: the job is finished
```

Indices are zero-padded, so sorting by name sorts by position.

## Code and tests

One module per part: `contracts.presets`, `.status`, `.job`, `.limits`, `.messages`, `.manifest`, `.paths`. Tests: `evals/test_contracts.py`, `evals/test_status.py`, `evals/test_limits.py`.
