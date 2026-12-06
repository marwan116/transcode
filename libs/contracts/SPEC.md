# Contracts

Shared by every service. Five parts: rendition presets, job statuses and progress, Pub/Sub message bodies, the job manifest, and object-storage keys. Changing any of these is a breaking change, so update this spec first.

## Rendition presets

| Name | Size | Video bitrate | Audio bitrate |
|---|---|---|---|
| `1080p` | 1920×1080 | 5 Mb/s | 128 kb/s |
| `720p` | 1280×720 | 2.5 Mb/s | 128 kb/s |
| `480p` | 854×480 | 1 Mb/s | 128 kb/s |

- Sizes are even, so libx264 accepts them.
- Lookup by name fails loudly on an unknown name.

## Job status

`JobStatus` values: `AWAITING_UPLOAD`, `SPLITTING`, `TRANSCODING`, `FINALIZING`, `DONE`, `FAILED`.

Allowed transitions:

```
AWAITING_UPLOAD ──► SPLITTING ──► TRANSCODING ──► FINALIZING ──► DONE
       │                │              │               │
       └────────────────┴──────────────┴───────────────┴──► FAILED
```

- `DONE` and `FAILED` are terminal.
- A transition outside this table raises `ValueError`. Services check before they write.
- Progress updates within `TRANSCODING` don't change status.

## Progress

`percent(tasks_done, tasks_total)` returns an integer in 0–99 while work remains and 0 when `tasks_total` is 0. Callers show 100 only when status is `DONE`, so a job never looks finished early.

## Messages

All bodies are UTF-8 JSON, with keys sorted.

**`TranscodeTask`**: one segment to transcode at one rendition. Published by the splitter app (and by `scripts/mvp_publish.py`), consumed by the worker.

```json
{"job_id": "j_01", "rendition": "720p", "segment_index": 3}
```

**`FinalizeJob`**: a job whose segments are all transcoded. Published by the worker that sees the full set, consumed by the finalizer app. It can arrive more than once.

```json
{"job_id": "j_01"}
```

## Job manifest

`Manifest(segments, renditions)`, written by the splitter to `{job}/manifest.json` before any task is published. The worker's fan-in check and the finalizer read it. `task_count` is `segments × len(renditions)`.

```json
{"renditions": ["1080p", "720p", "480p"], "segments": 3}
```

## Object keys

Relative to a bucket (`RAW_BUCKET` for the source, `WORK_BUCKET` for the rest) or the local runner's work directory.

```
{job}/source.mp4                    upload (raw bucket); the only name that starts a job
{job}/segments/{index:05d}.ts       source segment (splitter)
{job}/manifest.json                 job manifest (splitter, before publishing)
{job}/tasks.published               empty marker: every task was published (splitter, last)
{job}/{rendition}/{index:05d}.ts    transcoded segment (worker)
{job}/final/{rendition}.mp4         joined output (finalizer, local runner)
{job}/final/done.json               {"outputs": {rendition: key}} (finalizer, last)
```

Indices are zero-padded to five digits, so lexical order matches numeric order. `job_from_source_key(name)` returns the job ID for `{job}/source.mp4` and `None` for any other name.

The work bucket deletes objects after 7 days.

## Ownership

| Module | Defines |
|---|---|
| `contracts.presets` | rendition ladder |
| `contracts.status` | job statuses, allowed transitions, percent |
| `contracts.messages` | message dataclasses and JSON encoding |
| `contracts.manifest` | job manifest and its JSON encoding |
| `contracts.paths` | object key functions |
