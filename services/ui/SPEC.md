# UI

The web page people use: sign in with an emailed link, upload a video, watch it progress, download the results. It's a static app with no build step, and a tiny server that hands it its settings.

## Responsibilities

- Sign people in with a one-time link emailed to them (the Firebase Auth SDK), and send their ID token on every API call.
- Upload a chosen video straight to Cloud Storage with the policy the API returns.
- Show the person's jobs, and the selected job's stage, progress and download links.

It enforces nothing. The browser's checks on file type and size are a courtesy, and the API and Cloud Storage check everything again.

## Interface

- `GET /` and the static files: the app (`index.html`, `app.js`, `logic.js`, `style.css`). They're sent with `Cache-Control: no-cache`, so the browser checks its copy on every load (a `304` when unchanged), and a redeploy never runs a new page with an old script.
- `GET /config.js` sets `window.TRANSCODE_CONFIG`: the gateway URL and the Firebase web config. All of it is public by design. It's never cached, so a redeploy takes effect at once.

## Behavior

- A selected job is polled every 2 s, then every 10 s after the first minute. Polls send `If-None-Match`, so unchanged polls are cheap. Polling stops at `DONE` or `FAILED`, pauses while the tab is hidden, and waits out `Retry-After` on a `429`.
- Every status has a text label, not just a colour. Stage changes, not every percent tick, are announced to screen readers.
- A refused job creation (`429`) shows the reason and when to try again.
- Sign-in takes two visits. The form asks Identity Platform to email a link, and the page remembers the address in `localStorage`. Opening the link signs in and removes the link's one-time parameters from the address. A link opened in another browser asks for the address again.

## Code and tests

- `ui.app`: the server. `create_app(config)`; without a config it reads `GATEWAY_URL`, `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN` and `FIREBASE_PROJECT_ID`.
- `static/logic.js`: labels, the polling schedule and the sign-in link settings, with no DOM, so node can test them. `static/app.js` does sign-in, upload and rendering.
- Tests: `evals/test_ui_app.py` (the server, and a label for every job status), `evals/ui/logic.test.mjs` (node).
