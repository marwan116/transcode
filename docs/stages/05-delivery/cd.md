# Release and rollout

Part of [Stage 5](../05-delivery.md). Phase P5, plus P7 for contract compatibility. Needs [ci.md](ci.md).

## Goal

A merge to `main` builds each affected service once, deploys those digests to staging, checks them with the cloud evals, and, after approval, rolls them into production in traffic steps that check themselves and roll back on their own.

## Workflow: `.github/workflows/release.yml`

Runs on every push to `main`, one at a time (`concurrency: release`, no cancelling).

```
affected ──► build (ci-builder) ──► release.json {service: digest}
                                          │
                                          ▼
              staging (tf-staging, deployer)          automatic
              terraform apply · deploy digests at 100% · upload + pytest -m cloud
                                          │ pass
                                          ▼
              production (tf-production, deployer)    GitHub environment: approval
              terraform apply · per service: canary 10% → 50% → 100%
                                          │ any check fails
                                          ▼
                                 traffic back to the previous revision; job fails
```

## Build

For each affected service, `gcloud builds submit` ([images.md](images.md#build)) with `_TAG=$GITHUB_SHA`. The job writes `release.json`, which maps each built service to its digest, and uploads it as a workflow artifact. Every later step deploys from that file, so production can only run what staging ran.

If no service is affected (docs or evals only), the release still applies Terraform and stops.

## Staging

1. `terraform apply -var-file=env/staging.tfvars` as `tf-staging`.
2. For each service in `release.json`: `gcloud run deploy transcode-<s> --image <registry>/<s>@<digest> --region … --project …`, at 100%.
3. `scripts/upload.py` as a fresh test user, then `pytest -m cloud` against staging: the Stage 1–4 cloud evals.

## Production

The `production` GitHub environment requires an approval before its job starts.

1. `terraform apply -var-file=env/production.tfvars` as `tf-production`.
2. For each service in `release.json`, in order **finalizer → worker → splitter → api → ui** (readers before writers):

```bash
gcloud run deploy transcode-<s> --image …@<digest> --no-traffic --tag canary
gcloud run services update-traffic transcode-<s> --to-tags canary=10
scripts/verify_rollout.py transcode-<s> --revision <new> --window 10m
gcloud run services update-traffic transcode-<s> --to-tags canary=50
scripts/verify_rollout.py transcode-<s> --revision <new> --window 10m
gcloud run services update-traffic transcode-<s> --to-latest
```

   A service still on the placeholder image skips the canary and goes straight to 100%: there is no earlier release to compare with or roll back to.

3. `scripts/verify_rollout.py --check-digests release.json` confirms each production service runs the staging digest.

## Rollout checks: `scripts/verify_rollout.py`

Reads Cloud Monitoring for the new revision over the window, and exits non-zero if any limit is crossed.

| Signal | Metric | Limit |
|---|---|---|
| Server errors | `run.googleapis.com/request_count`, response class `5xx`, this revision | over 2% of its requests |
| Latency (API, UI) | `run.googleapis.com/request_latencies` p95, this revision | over 2× the old revision's |
| Dead letters (pipeline) | `pubsub.googleapis.com/subscription/num_undelivered_messages` on the dead-letter subscriptions | any increase |
| Too little traffic | requests to this revision | fewer than 20: keep waiting, up to 3 windows |

The limits are constants in the script, to be tuned after the first releases.

On failure the job runs:

```bash
gcloud run services update-traffic transcode-<s> --to-revisions <previous>=100
```

and stops. Services already promoted in this release stay on the new version, which the compatibility rule makes safe. The durable fix is a revert commit, which goes through the same pipeline.

## Contract compatibility

During a rollout, old and new revisions read the same topics and the same Firestore documents. Every release must read what the previous release writes, and the reverse.

- A new field is optional, with a default, for one release before anything relies on it.
- A field is renamed in three releases: read both names, write the new one, then stop reading the old.
- A field is never removed while a running release still writes it.

`evals/fixtures/messages/` holds one JSON sample per message type (`TranscodeTask`, `FinalizeJob`, the Eventarc upload event) and per Firestore document shape, as the previous release writes it. `evals/test_contract_compat.py` checks that the current code reads every fixture. A release that intentionally changes a shape adds the new fixture and keeps the old one until the change completes.

## Why not Cloud Deploy

Cloud Deploy has canaries, approvals and rollbacks built in. But it deploys a whole service manifest, so it would overwrite settings Terraform owns, or Terraform would have to give up the services. `gcloud run deploy --image` changes only the image, which keeps the ownership split in [environments.md](environments.md#who-owns-what). If the services ever move out of Terraform, Cloud Deploy becomes the better fit.

## Evals (gate)

- A merge that changes only `services/ui` deploys only `ui`, to staging and then production.
- Staging runs the cloud evals on every release.
- Rollback drill on staging: deploy a revision that returns `500`, run the canary steps against staging, and see traffic return to the old revision without a rebuild. The drill also confirms the traffic split applies to Pub/Sub and Eventarc pushes.
- `--check-digests` passes after every production release.
- `evals/test_contract_compat.py` fails when a fixture field is removed from its contract.
