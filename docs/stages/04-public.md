# Stage 4: Public (sign-in, a web UI, per-user limits)

Status: design. This doc is the spec for Stage 4 until it's built. Each component's `SPEC.md` changes in the same commit as the code that makes it true.

## Goal

Anyone with a Google account can open a web page, sign in, upload a video, watch it progress and download the results. Each person sees only their own jobs, and limits keep one person from running up the bill.

## What changes

```
Stage 3                                    Stage 4
-------                                    -------
you call the API with your gcloud token    browser signs in with Google (Identity Platform)
                                           and calls API Gateway with its ID token        NEW
API is private; the Owner may call it      API is private; only the gateway may call it   CHANGED
jobs have no owner                         jobs have an owner; others' jobs are 404       CHANGED
                                           GET /v1/jobs lists your jobs                   NEW
no limits                                  5 jobs/hour, 20/day, 2 active per person       NEW
make upload / verify                       a web UI on Cloud Run; scripts and evals sign
                                           in as throwaway test users                     NEW
```

The pipeline behind the API (splitter, worker, finalizer) doesn't change.

## In scope

- Google sign-in through Identity Platform, the Firebase Auth backend.
- API Gateway in front of the API, checking each request's ID token.
- Job ownership and listing in the API.
- Per-person limits on job creation.
- The web UI, served from Cloud Run.
- Test users for scripts and cloud evals, without a browser.

## Out of scope (later)

Rate limits on status polls, a cap on video length, choosing renditions per job, resumable uploads for large files, and failing jobs whose upload never arrives or whose messages are dead-lettered. These belong to Stage 5 or later.

## How a request is trusted

```
browser ──Google sign-in──► Identity Platform ──► ID token (1 h, auto-refreshed)
browser ──Bearer ID token──► API Gateway
          gateway checks the token's signature, issuer and audience; else 401
          gateway ──its own identity token──► transcode-api (Cloud Run)
          + X-Apigateway-Api-Userinfo: the checked token's claims
API reads the user's ID (`sub`) from that header; no header → 401
```

The API trusts the header because only the gateway's service account may invoke it. A request that skips the gateway never reaches the app.

## API changes

- Every endpoint needs a signed-in user. A missing or unreadable user header is `401`.
- `POST /v1/jobs` records the caller as the job's owner, after checking their limits.
- `GET /v1/jobs/{id}` returns `404` for a job that belongs to someone else, the same as for a job that doesn't exist, so job IDs leak nothing.
- New `GET /v1/jobs` lists the caller's jobs, newest first, at most 50.
- CORS: the API answers browser preflight checks for the UI's origin only. The gateway passes them through without a token.

## Limits

| Limit | Value | When exceeded |
|---|---|---|
| New jobs | 5 per hour and 20 per day, per person | `429`, code `too_many_jobs`, with `Retry-After` |
| Active jobs | 2 per person | `429`, code `too_many_active_jobs` |

A job counts as active while it's being split, transcoded or finalized. An `AWAITING_UPLOAD` job counts only for the 15 minutes its upload policy is valid, so an abandoned upload doesn't block its owner. Only the last day's jobs are looked at, so a job stuck mid-pipeline stops counting after a day.

The check and the job creation happen in one Firestore transaction on a per-person document, so two requests at once can't both slip under a limit. Limits are API constants, the same for everyone.

## UI

A small static app (HTML, CSS, JavaScript, no build step), served by a public Cloud Run service from the shared image (`APP=ui`). It loads the Firebase Auth SDK, and gets its config (gateway URL, Firebase web config) from the server at `/config.js`. All of it is public by design.

- **Sign in** with Google. The page shows the limits before sign-in.
- **New job:** pick or drop a file. The browser checks the type and size as a courtesy; the server checks again.
- **Your jobs:** newest first, each with its stage and a progress bar.
- **Job:** stage, percent, download links once done, and the error if it failed.

The browser uploads straight to Cloud Storage with the signed policy, so the raw bucket allows CORS from the UI's origin. It polls a job every 2 s, then every 10 s after a minute, sending `If-None-Match` so unchanged polls are cheap. It stops while the tab is hidden, and on `429` waits `Retry-After`. Every status has a text label, not just a colour.

## Test users

Scripts and cloud evals can't click through Google sign-in. Instead they mint a custom token for a made-up user ID, signed by the `transcode-evals` service account through IAM. They trade it at Identity Platform for a normal ID token. To the gateway and the API, that user looks like anyone else.

The person running Terraform may sign as `transcode-evals`; the stack grants this to the identity that applies it. Each eval run uses fresh user IDs, so runs never hit each other's limits.

## Infrastructure added

- **APIs:** Identity Platform, Firebase, API Gateway (with Service Management and Service Control), API Keys.
- **Provider:** `google-beta`, for API Gateway and Firebase.
- **Firebase** on the project, which provides the sign-in handler at `{project}.firebaseapp.com`.
- **Identity Platform:**
  - The Google provider, with an OAuth client ID and secret from `terraform.tfvars`.
  - Authorized domains: the UI's host and `{project}.firebaseapp.com`.
- **A browser API key,** restricted to the Identity Platform APIs.
- **API Gateway:**
  - The `transcode` API, its config rendered from `infra/openapi.yaml.tftpl`, and a gateway in `var.region`.
  - A `transcode-gateway` service account, which is the only invoker of `transcode-api`.
- **The `transcode-ui` Cloud Run service,** open to everyone (`allUsers` invoker).
- **CORS on the raw bucket** for the UI's origin.
- **The `transcode-evals` service account,** with token creation granted to the operator.
- **Outputs:** `gateway_url`, `ui_url`, `web_api_key`.

## The manual steps

**Before the first apply: add Firebase in the console.** With a user account, the Firebase API refuses to add Firebase (`403 The caller does not have permission`) until that account accepts the Firebase terms, and only the console asks for them. Once per project:

1. In the Firebase console, add Firebase to the existing Google Cloud project, accept the terms, and leave Google Analytics off.
2. Import it, so Terraform manages it instead of creating it:
   `terraform -chdir=infra import -var project_id=… -var region=… google_firebase_project.default projects/…`

**After the first apply: the Google sign-in client.** Terraform can't create a Google sign-in client for outside users, so the runbook includes these console steps, done once per project:

1. **OAuth consent screen:**
   - Choose External, with only the basic scopes: email, profile and openid.
   - Set it to "In production". In testing mode, only listed test users can sign in.
   - Basic scopes need no Google review.
2. **OAuth client** of type "Web application":
   - Authorized JavaScript origin: the `ui_url` output.
   - Redirect URI: `https://{project}.firebaseapp.com/__/auth/handler`.
3. **Put the client ID and secret** in `terraform.tfvars` as `google_oauth_client_id` and `google_oauth_client_secret`. Then apply again.

The UI's URL only exists after the first apply, so a fresh project applies once without the client and once with it. Without a client, Google sign-in is off but everything else works, test users included.

## Evals (gate)

Written first, failing, before the code.

| Eval | File | Runs |
|---|---|---|
| No user header → `401`; another person's job → `404`; listing shows only your jobs, newest first | `evals/test_api_app.py` | locally |
| 6th job in an hour → `429` `too_many_jobs` with `Retry-After`; 3rd active job → `429` `too_many_active_jobs`; an expired, never-uploaded job doesn't count | `evals/test_limits.py`, `evals/test_jobs_store.py`, `evals/test_api_app.py` | locally |
| CORS preflight from the UI origin is allowed, from another origin it isn't | `evals/test_api_app.py` | locally |
| UI serves the page and a `/config.js` built from its environment | `evals/test_ui_app.py` | locally |
| Every job status has a UI label; the polling schedule backs off and honours `Retry-After` | `evals/ui/*.test.mjs` (`node --test`) | locally |
| Through the gateway: no token → `401`; a test user's job reaches `DONE` with working links; a second user gets `404` on it and doesn't see it in their list; a third active job → `429` | `evals/test_public_cloud.py` | `make verify` |
| A browser preflight from the UI's origin passes the gateway | `evals/test_public_cloud.py` | `make verify` |
| In a browser: sign in with Google, upload a video, watch it reach `DONE`, download an output | by hand | gate |

The Stage 1–3 cloud evals keep running on the same job.

## Runbook

```bash
make test                      # 1. local evals (pytest and node)
make infra-init                # 2. download the google-beta provider,
                               #    then add Firebase and import it (the manual steps)
make infra-plan                # 3. read the plan
make infra-apply               # 4. the UI and gateway come up, Google sign-in still off
                               # 5. the sign-in client (the manual steps), then make infra-apply again
make deploy                    # 6. one image, five services
make upload                    # 7. as a fresh test user, through the gateway; prints JOB=… OWNER=…
make verify JOB=… OWNER=…      # 8. cloud evals
                               # 9. open the ui_url output in a browser and try it
make teardown                  # 10. when done
```

## Risks

- **CORS through the gateway** follows docs written for its sibling, Cloud Endpoints. The preflight cloud eval checks it on the real gateway.
- **Gateway configs can't change in place.** Each change creates a new config before the old one is removed (`create_before_destroy`, a name prefix).
- **Sign-in handler.** The popup flow depends on Firebase serving `{project}.firebaseapp.com/__/auth/handler` once Firebase is on the project. The browser check at the gate catches it if not.
- **Teardown keeps some things.** Firebase and Identity Platform stay enabled on the project after teardown, and the OAuth client is console-made, so it stays too. None of them costs anything while unused.

## Decisions

1. **API Gateway checks identity, not the app.** Auth lives in one place outside the code, and the API stays private.
2. **Google sign-in with documented console steps.** It's the sign-in people expect. The steps are small, once per project, and written down: adding Firebase, and the sign-in client.
3. **The UI runs on Cloud Run from the shared image.** It needs no new tooling, and it deploys and tears down with everything else.
4. **Limits live in the API, in Firestore.** The gateway can't count per person without a shared store. Firestore keeps the project at zero cost when idle.
5. **Test users from custom tokens.** Automated checks go through the real gateway with real ID tokens, with no passwords anywhere and no browser.
