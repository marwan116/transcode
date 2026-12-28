# Environments and Terraform

Part of [Stage 5](../05-delivery.md). Phase P3.

## Goal

The same Terraform stack runs `dev`, `staging` and `production`, each in its own project. State lives in a bucket, provider versions are locked, and a pipeline, not a laptop, applies `staging` and `production`.

## Projects

```
            ops project (made once, by a person)
            ├─ Artifact Registry "transcode"      images, pulled by every env
            ├─ GCS bucket "…-tfstate"             one prefix per env, versioned
            ├─ Workload Identity pool "github"    CI signs in here, no keys
            └─ CI service accounts                ci-builder, deployer, tf-plan, tf-staging, tf-production
                    │ deploy / apply
     ┌──────────────┼───────────────┐
  dev project   staging project   production project
  (make, laptop) (pipeline)       (pipeline, approval)
```

Each env project holds the whole service stack, unchanged from Stage 4: its own buckets, Firestore, gateway, sign-in and users.

## Terraform layout

```
infra/
  bootstrap/            NEW root: the ops project's resources; applied by a person, once
  *.tf                  the service stack, as today; one root for every env
  env/
    dev.tfvars          project_id, region, budget
    staging.tfvars
    production.tfvars
    dev.gcs.tfbackend   bucket + prefix = "env/dev"
    staging.gcs.tfbackend
    production.gcs.tfbackend
  .terraform.lock.hcl   committed (it is Terraform's uv.lock)
```

```bash
terraform -chdir=infra init -backend-config=env/staging.gcs.tfbackend
terraform -chdir=infra plan -var-file=env/staging.tfvars
```

`make` targets take `ENV=dev` (the default) and pass these two files.

## State

- `terraform { backend "gcs" {} }` in `versions.tf`. The bucket and prefix come from the env's `.tfbackend` file.
- The bucket has versioning on, so a bad apply can be undone from an older state.
- GCS locks the state during an apply, so two runs can't write at once.
- Migrating `dev`'s local state: `terraform init -migrate-state -backend-config=env/dev.gcs.tfbackend`.
- `.gitignore`: remove `infra/.terraform.lock.hcl`, keep the state patterns.

## Who owns what

Terraform and the pipeline both touch the Cloud Run services. Each owns different fields.

| Field | Owner |
|---|---|
| service account, env vars, scaling, CPU, memory, ingress, IAM | Terraform |
| container image | pipeline (`gcloud run deploy --image …@sha256`) |
| traffic split and revision tags | pipeline (`gcloud run services update-traffic`) |

Each of the five `google_cloud_run_v2_service` resources gets:

```hcl
lifecycle {
  ignore_changes = [
    template[0].containers[0].image, # set by the release pipeline
    traffic,                         # canary steps
    client, client_version,          # written by gcloud
  ]
}
```

`var.image` goes away. A new service starts on the placeholder image (`us-docker.pkg.dev/cloudrun/container/hello`) until its first deploy. Settings change through Terraform, so a deploy never resets them.

## Cross-project images

Images live in `ops`. Each env's Cloud Run service agent (`service-{number}@serverless-robot-prod.iam.gserviceaccount.com`) gets `roles/artifactregistry.reader` on the `transcode` repository. `infra/bootstrap/` takes the env project numbers as input.

## Bootstrap

`infra/bootstrap/` replaces `make bootstrap`. A person with rights on the folder or billing account applies it once:

1. Create the state bucket, the registry, the Workload Identity pool and provider, and the CI service accounts.
2. Grant each CI account its narrow role ([ci.md](ci.md#identities)).
3. Move its own state into the bucket it just made (`-migrate-state`).

`transcode-terraform` stays for `dev`, used from a laptop as today. In `staging` and `production`, Terraform acts as `tf-staging` or `tf-production`, and only from the pipeline.

## Evals (gate)

- `terraform plan` shows no changes for `dev` after the state migration.
- `staging` and `production` apply from scratch, then plan clean.
- After a pipeline deploy, `terraform plan` still shows no changes to images or traffic.

## Decisions

1. **One stack, many envs, selected by files.** Envs can't drift in structure, only in values. Terraform workspaces were the alternative; files make the env explicit in every command.
2. **An `ops` project.** The registry and state outlive any env's teardown, and one registry serves every env, so production runs the image staging tested.
3. **Terraform ignores image and traffic.** The pipeline changes them many times a day; Terraform changes the rest rarely and visibly.
