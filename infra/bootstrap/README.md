# Bootstrap (ops project)

Applied once, by a person with rights on the billing account. It makes the `ops`, `staging` and `production` projects, the shared registry, the Terraform state bucket and the CI identities. See [environments.md](../../docs/stages/05-delivery/environments.md).

```bash
cd infra/bootstrap
cp bootstrap.tfvars.example bootstrap.tfvars      # fill in; gitignored
mv backend.tf backend.tf.off                       # no bucket yet, so start with local state
terraform init
terraform apply -var-file=bootstrap.tfvars         # 1. make everything, with local state

bucket=$(terraform output -raw state_bucket)       # 2. move this state into the new bucket; read its name
mv backend.tf.off backend.tf                       #    first, as output fails once the backend changes
terraform init -migrate-state -backend-config=bucket=$bucket
```

Then:

3. Set up GitHub from the repo root: `infra/bootstrap/github.sh OWNER/REPO`. It sets the Actions variables, the billing secret, the `staging` and `production` environments and branch protection on `main`. Safe to rerun; `--dry-run` only prints.
4. Move `dev`'s state into the bucket: `make infra-init ENV=dev MIGRATE=1` from the repo root.
5. Create the empty state of `staging` and `production`: `infra/bootstrap/init-states.sh OPS_PROJECT`. The PR plan can read state but not create it.
6. Apply `staging` and `production` once from the pipeline (or by hand as `tf-staging`, `tf-production`).
