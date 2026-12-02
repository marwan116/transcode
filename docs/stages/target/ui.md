# UI

Target design. Nothing in this file is built; each stage doc in `docs/stages/` takes the part it builds.

Static web app where people upload a video and watch its progress. Anyone with a Google account and the URL can use it. They don't need access to the GCP project.

## Hosting

Firebase Hosting (free tier), in the same Firebase project as the auth. The UI is plain HTML, CSS and JavaScript, with no build step. It loads the Firebase Auth SDK. The config in the page (API base URL, Firebase web config) is public by design. No secrets go in the client.

## Screens

1. **Sign in.** Google sign-in only in v1. The page shows the usage limits before sign-in.
2. **New job.** Drag and drop or file picker. Checks the file type (`video/*`) and size (2 GiB) in the browser as a convenience. The server re-checks everything.
3. **Jobs.** A list of the user's jobs, newest first. Each row shows a stage stepper and a progress bar.
4. **Job detail.** Stage, percent, and per-rendition download links once `DONE`. Shows the error message on `FAILED`.

## Upload flow

```
UI                         Gateway/API                    GCS
 │ POST /v1/jobs (token)      │                              │
 │──────────────────────────► │ 202 {job_id, upload_policy}  │
 │ ◄──────────────────────────│                              │
 │ POST file (signed policy)  │                              │
 │──────────────────────────────────────────────────────────►│ raw/{job}/source.mp4
 │ start polling GET /v1/jobs/{job_id}                       │
```

The browser uploads directly to GCS with the signed POST policy. Bytes never pass through the gateway or the API. The POST uses a resumable upload for large files (phase 2).

## Progress polling

- Poll `GET /v1/jobs/{job_id}` every 2 s while the job is not `DONE` or `FAILED`.
- After 60 s on one job, back off to every 10 s.
- Send `If-None-Match` with the last ETag. A `304` means nothing changed, so don't re-render.
- Stop polling when the tab is hidden for more than 5 minutes. Resume when it's visible.
- On `429`, wait for `Retry-After`, then resume. Show a countdown.
- Announce stage changes through an `aria-live="polite"` region. Don't announce every percent tick.

## States the UI shows

| Job status | Shown as | Action |
|---|---|---|
| `AWAITING_UPLOAD` | "Waiting for your upload" | Upload button stays active |
| `SPLITTING` | "Preparing your video" | none |
| `TRANSCODING` | "Transcoding: 12 of 60 steps" | progress bar |
| `FINALIZING` | "Packaging outputs" | none |
| `DONE` | "Ready" | download links |
| `FAILED` | "Failed: <error message>" | none, offer a new job |

## Failure handling

| Case | Behaviour |
|---|---|
| Network drop during upload | Resume the upload from the last byte (phase 2). In v1, restart. |
| Network drop during polling | Retry with backoff. Show a "reconnecting" banner. Keep the last known state. |
| Signed download URL expired (1 hour) | Re-fetch the job to get a new URL. |
| Token expired | Refresh the ID token and retry once. If that fails, return to sign-in. |

## Limits the UI shows

- 2 GiB per file, 60 minutes of video
- 5 new jobs per hour, 2 active at a time
- Outputs are deleted after 7 days

## Accessibility

- Keyboard reachable: drop zone has a button fallback.
- Progress bars use `role="progressbar"` with `aria-valuenow`.
- Colour is never the only status signal: each state has a text label.

## Evals

- L6 UI end-to-end (planned, phase 2): Playwright signs in against the Firebase Auth emulator, uploads the fixture, and waits for `DONE` through polling. It fails if polling stops before a terminal state.
- L6 UI unit (planned): the status-to-label table matches the JobStatus enum; every enum value has a label.

## Status

Scaffold only. `src/index.html` is a placeholder.
