# Infrastructure

One Terraform stack that runs the whole pipeline on Google Cloud, and tears it all down again. Each component has its own file, and each stage adds to the same stack.

## What it runs

```
client ──► transcode-api ──► Firestore "transcode" (job state)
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

- Four Cloud Run services, all from one image. `APP` picks which app runs. The three that run ffmpeg take one request per instance (2 vCPU, up to 600 s each). The API takes 80 at a time.
- Two buckets. Raw holds uploads and work holds everything else. Both delete objects after 7 days.
- Each push subscription retries a failing message, then moves it to a dead-letter topic. A pull subscription on each dead-letter topic keeps those messages for 7 days, so they can be inspected.
- Every service scales to zero, so an idle project costs close to nothing. An optional budget alert catches mistakes.

## Identities

Every caller has its own service account with only what it needs.

| Who | May |
|---|---|
| `transcode-api` | read and write jobs; sign as itself; create in raw and read work, because its signed URLs act as it |
| `transcode-splitter` | read raw; read and write work; publish tasks; read and write jobs |
| `transcode-worker` | read and write work; publish `FinalizeJob`; read and write jobs |
| `transcode-finalizer` | read and write work; read and write jobs |
| `transcode-push` | invoke the worker and finalizer: the identity Pub/Sub pushes as |
| `transcode-eventarc` | invoke the splitter and receive events: the identity Eventarc delivers as |

The Google-managed agents get only what their part needs. Pub/Sub's may mint tokens as `transcode-push` and move failed messages to the dead-letter topics. Cloud Storage's may publish the events Eventarc consumes.

No service is public. Each accepts only callers with a valid identity token and the invoker role. You call the API as the project Owner.

## Rules

- All changes go through this stack, never the console, so a plan always shows the truth.
- Read every plan before applying it.
- Names start with `transcode-` (topics `finalize-jobs*` aside), and buckets with the project ID.

## Rollout

The first apply runs Google's placeholder image, because the registry must exist before an image can be pushed to it. `make deploy` then builds the image, tags it with the commit's short SHA, and points all four services at it. Commit before deploying, so the tag matches the code.

Settings live in a gitignored `terraform.tfvars`, with `terraform.tfvars.example` as the template. The ones that matter are `project_id`, `region`, the per-service instance caps, `max_delivery_attempts` (default 5), and the optional budget. Outputs give the API URL, bucket names, service URLs and dead-letter subscriptions used by `make upload` and `make verify`.

## When things go wrong

- **Apply fails with permission errors right after APIs are enabled.** Google's service agents take a few minutes to get their permissions. The stack waits 90 s before creating the Eventarc trigger; if that isn't enough, apply again.
- **An upload never starts a job.** Check the splitter's logs, and that the job was created through the API.
- **`POST /v1/jobs` returns 500.** The API can't sign yet, usually because its grant on itself is still propagating.
- **An upload returns `400 InvalidPolicyDocument`.** The file broke the upload policy: wrong key, type or size, or the policy expired. The response names the failed condition.
- **A job stalls.** Pull the matching `*-dlq-hold` subscription, then read that service's logs.
- **Creating the `transcode` database fails right after a teardown.** The name isn't free yet. Wait a few minutes.

## Decisions

1. **Push, not pull.** Cloud Run scales on incoming requests, so push makes the backlog drive scale-out.
2. **One image for every service.** One build, the same ffmpeg everywhere.
3. **Raw uploads in their own bucket.** Eventarc filters by bucket only, and a shared bucket would trigger the splitter on its own writes.
4. **`objectUser` on the work bucket.** Redelivered work overwrites objects, which needs delete. `objectAdmin` would add powers nothing uses.
5. **Local state, force-destroyed buckets, and a named database deleted on teardown.** This is a throwaway learning project. Teardown must be one command, and it leaves the project's default database alone.
6. **A fixed 90 s wait for the Eventarc agent.** It keeps a fresh apply to a single run. A separate bootstrap stack would also fix it, at the cost of a second stack.
7. **The API signs as its own account.** Cloud Run has no key file, so signing goes through IAM.

## Checks

`terraform fmt` and `terraform validate` on every change. The cloud evals (`make verify`) on a deployed stack at each stage gate.
