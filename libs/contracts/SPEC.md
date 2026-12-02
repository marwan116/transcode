# Contracts

Shared by every service. Four parts: rendition presets, job statuses and progress, Pub/Sub message bodies, and object-storage keys. Changing any of these is a breaking change, so update this spec first.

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

**`TranscodeTask`**: one segment to transcode at one rendition. The local runner (`scripts/run_local.py`) makes one per rendition and segment; the worker app receives it in a Pub/Sub push.

```json
{"job_id": "j_01", "rendition": "720p", "segment_index": 3}
```

**`FinalizeJob`**: a job whose segments are all transcoded. Defined and round-trip tested; no service sends or receives it.

```json
{"job_id": "j_01"}
```

## Object keys

Relative to the work bucket (`WORK_BUCKET`) or the local runner's work directory.

```
{job}/segments/{index:05d}.ts       source segment (splitter output)
{job}/{rendition}/{index:05d}.ts    transcoded segment (worker output)
{job}/final/{rendition}.mp4         joined output (local runner only)
```

Indices are zero-padded to five digits, so lexical order matches numeric order.

The work bucket deletes objects after 7 days.

## Ownership

| Module | Defines |
|---|---|
| `contracts.presets` | rendition ladder |
| `contracts.status` | job statuses, allowed transitions, percent |
| `contracts.messages` | message dataclasses and JSON encoding |
| `contracts.paths` | object key functions |
