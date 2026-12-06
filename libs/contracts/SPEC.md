# Contracts

Shared by every service. Six parts: rendition presets, job statuses and progress, the job record, Pub/Sub message bodies, the job manifest, and object-storage keys. Changing any of these is a breaking change, so update this spec first.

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
- `reached(current, target)` is `True` when `current` is `target` or later on the forward path. `FAILED` reaches only itself. The job store treats a request for a reached status as a no-op.
- Progress updates within `TRANSCODING` don't change status.

## Progress

`percent(tasks_done, tasks_total)` returns an integer in 0–99 while work remains and 0 when `tasks_total` is 0. The API shows 100 only when status is `DONE`, so a job never looks finished early. Services write the status; the API derives `percent` when it responds.

## Job record

`Job` in `contracts.job`: `job_id`, `status`, `created_at`, `updated_at`, `tasks_total` (0 until the splitter sets it), `tasks_done`, `outputs` (`{rendition: work-bucket key}`, set with `DONE`), and `error` (`JobError(code, message)` or `None`). `to_dict` and `from_dict` are its stored form; the job ID is the document name.

- `new_job_id()`: `j-` and 16 hex characters (64 random bits).
- Error codes: `not_video` (ffmpeg could not split the upload), `source_missing` (the upload event arrived but the object is gone).

## Messages

All bodies are UTF-8 JSON, with keys sorted.

**`TranscodeTask`**: one segment to transcode at one rendition. Published by the splitter, consumed by the worker. `task_id` is `{rendition}-{index:05d}`, stable across redeliveries.

```json
{"job_id": "j_01", "rendition": "720p", "segment_index": 3}
```

**`FinalizeJob`**: a job whose segments are all transcoded. Published by the worker whose task brings the count to the total, consumed by the finalizer app. It can arrive more than once.

```json
{"job_id": "j_01"}
```

## Job manifest

`Manifest(segments, renditions)`, written by the splitter to `{job}/manifest.json` before any task is published. The finalizer reads it. `task_count` is `segments × len(renditions)`.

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
| `contracts.status` | job statuses, allowed transitions, `reached`, percent |
| `contracts.job` | job record, job error, job IDs, error codes |
| `contracts.messages` | message dataclasses and JSON encoding |
| `contracts.manifest` | job manifest and its JSON encoding |
| `contracts.paths` | object key functions |
