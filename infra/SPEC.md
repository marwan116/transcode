# Infrastructure

One Terraform stack that runs the whole service on Google Cloud, and tears it all down again: the pipeline, the job API behind API Gateway, sign-in, and the web UI. Each component has its own file, and each stage adds to the same stack.

## What it runs

```
browser ──► transcode-ui (public: page and /config.js)
   │ ID token from Identity Platform (email-link sign-in)
   ▼
API Gateway "transcode" ──► transcode-api ──► Firestore "transcode" (jobs)
   │ signed upload
   ▼
raw bucket ──Eventarc──► transcode-splitter ──► topic transcode-tasks
                                                  │ push
                                                  ▼
                              work bucket ◄── transcode-worker × N
                                                  │ last task
                                                  ▼
                              topic finalize-jobs ──push──► transcode-finalizer
```

- Five Cloud Run services, each from its own image, which sets `APP` itself. Terraform ignores each service's image and traffic split: `make deploy` and the release pipeline set those. The three that run ffmpeg take one request per instance (2 vCPU, up to 600 s each). The API and UI take 80 at a time.
- API Gateway checks every API call's ID token against Identity Platform, then calls the API as `transcode-gateway`. Its config is rendered from `openapi.yaml.tftpl`.
- Identity Platform signs people in with one-time links it emails, with Firebase hosting the link handler. Passwords are off. A browser API key, limited to the sign-in APIs, identifies the project.
- Two buckets. Raw holds uploads and work holds everything else. Both delete objects after 7 days. Raw accepts browser uploads from the UI's origin only.
- A Firestore index on jobs by owner and creation time serves the job list and the limit check.
- Each push subscription retries a failing message, then moves it to a dead-letter topic. A pull subscription on each dead-letter topic keeps those messages for 7 days, so they can be inspected.
- Every service scales to zero, so an idle project costs close to nothing. An optional budget alert catches mistakes.

## Identities

Every caller has its own service account with only what it needs.

| Who | May |
|---|---|
| `transcode-gateway` | invoke the API, and nothing else |
| `transcode-api` | read and write jobs; sign as itself; create in raw and read work, because its signed URLs act as it |
| `transcode-splitter` | read raw; read and write work; publish tasks; read and write jobs |
| `transcode-worker` | read and write work; publish `FinalizeJob`; read and write jobs |
| `transcode-finalizer` | read and write work; read and write jobs |
| `transcode-push` | invoke the worker and finalizer: the identity Pub/Sub pushes as |
| `transcode-eventarc` | invoke the splitter and receive events: the identity Eventarc delivers as |
| `transcode-ui` | nothing: it serves static files |
| `transcode-evals` | nothing; the person who applies the stack may sign as it, to make test users |

The Google-managed agents get only what their part needs. Pub/Sub's may mint tokens as `transcode-push` and move failed messages to the dead-letter topics. Cloud Storage's may publish the events Eventarc consumes.

Only the UI is public. Every other service accepts only callers with a valid identity token and the invoker role. The API's only invoker is the gateway, so the user the gateway names is the user the API trusts. Project Owners can still call it directly, which is fine for a learning project.

## Rules

- All changes go through this stack, never the console, so a plan always shows the truth.
- Read every plan before applying it.
- Names start with `transcode-` (topics `finalize-jobs*` aside), and buckets with the project ID.

## Rollout

One root serves `dev`, `staging` and `production`, each in its own project. State lives in the ops project's bucket (made by `infra/bootstrap/`) under `env/<name>`; `make infra-init ENV=…` and the release pipeline pass the bucket and prefix. `infra/.terraform.lock.hcl` is committed.

On `dev`, Terraform acts as `transcode-terraform` (`terraform_service_account`), a service account that `make bootstrap` creates once per project with gcloud. It is Owner of the project and may manage budgets on its billing account, and the person running Terraform may act as it. In the pipeline, Terraform signs in directly as `tf-staging` or `tf-production`. The `identity` provider alone keeps the caller's own credentials, to read their email: a person's on a laptop, the pipeline account's in CI.

A new service starts on Google's placeholder image. `make deploy` builds one image per service, tags it with the commit SHA (`-dirty` for uncommitted changes), and points each service at its digest.

Per-env settings live in `env/<name>.tfvars`, which hold no IDs. `project_id` and the billing account come from `make` (`local.mk`) or from GitHub variables. The ones that matter are `project_id`, `region`, the per-service instance caps, `max_delivery_attempts` (default 5), and the optional budget. Outputs give the gateway and UI URLs, the browser API key, the evals account, bucket names, service URLs and dead-letter subscriptions used by `make upload` and `make verify`.

## When things go wrong

- **Apply fails with permission errors right after APIs are enabled.** Google's service agents take a few minutes to get their permissions. The stack waits 90 s before creating the Eventarc trigger; if that isn't enough, apply again.
- **An upload never starts a job.** Check the splitter's logs, and that the job was created through the API.
- **`POST /v1/jobs` returns 500.** The API can't sign yet, usually because its grant on itself is still propagating.
- **The gateway answers 403 or 503 right after it's created.** Its managed service or invoker grant is still propagating. Wait a few minutes.
- **Every call through the gateway is 401.** The token isn't an Identity Platform ID token for this project, or it expired after its hour.
- **`make upload` fails signing a custom token.** Your grant on `transcode-evals` is still propagating, or gcloud is signed in as someone other than the person who applied.
- **Sign-in fails with `auth/unauthorized-domain`.** The page was opened on the UI's other run.app address. Open the `ui_url` output.
- **Apply fails to impersonate `transcode-terraform`.** Run `make bootstrap`, or wait a minute for its grants to propagate.
- **Making the UI public fails.** An organization policy forbids `allUsers`. A personal project has none.
- **An upload returns `400 InvalidPolicyDocument`.** The file broke the upload policy: wrong key, type or size, or the policy expired. The response names the failed condition.
- **A job stalls.** Pull the matching `*-dlq-hold` subscription, then read that service's logs.
- **Creating the `transcode` database fails right after a teardown.** The name isn't free yet. Wait a few minutes.

## Decisions

1. **Push, not pull.** Cloud Run scales on incoming requests, so push makes the backlog drive scale-out.
2. **One image per service.** A UI change doesn't restart the pipeline, and only the media services carry ffmpeg ([images.md](../docs/stages/05-delivery/images.md)).
3. **Raw uploads in their own bucket.** Eventarc filters by bucket only, and a shared bucket would trigger the splitter on its own writes.
4. **`objectUser` on the work bucket.** Redelivered work overwrites objects, which needs delete. `objectAdmin` would add powers nothing uses.
5. **Force-destroyed buckets, and a named database deleted on teardown.** `dev` is a throwaway learning project. Teardown must be one command, and it leaves the project's default database alone. `make teardown` refuses any env but `dev`.
6. **A fixed 90 s wait for the Eventarc agent.** It keeps a fresh apply to a single run. A separate bootstrap stack would also fix it, at the cost of a second stack.
7. **The API signs as its own account.** Cloud Run has no key file, so signing goes through IAM.
8. **The UI's URL is computed, not read.** The API and the sign-in domains need it, and the UI needs the gateway, which needs the API. Cloud Run's deterministic URL breaks the cycle.
9. **Test users sign in with custom tokens.** The evals need real ID tokens without a browser. A role-less account signs them, and only the person who applies the stack may use it.
10. **Terraform acts as a service account.** Firebase won't let a person add it to a project through the API until they accept its terms in the console. A service account has no such step, so the stack applies with no console steps.
11. **Email-link sign-in.** Google sign-in needs an OAuth client, which no public API creates. Email links are configured entirely in Terraform.

## Checks

`terraform fmt` and `terraform validate` on every change. The cloud evals (`make verify`) on a deployed stack at each stage gate.
