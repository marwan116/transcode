# CI identities: GitHub Actions signs in through Workload Identity Federation, with no key files.
#
#   GitHub job --OIDC token--> pool "github" --impersonate--> one of the accounts below
#
# The provider accepts tokens from this one repository only, by its numeric ID: a name can be
# taken over after a rename or delete, an ID is never reused. Each account's
# workloadIdentityUser binding narrows that further, by branch or GitHub environment.

resource "google_iam_workload_identity_pool" "github" {
  project                   = google_project.ops.project_id
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.ops]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = google_project.ops.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub OIDC"

  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
    "attribute.ref"           = "assertion.ref"
    "attribute.environment"   = "assertion.environment"
    "attribute.event_name"    = "assertion.event_name"
  }
  attribute_condition = "assertion.repository_id == '${var.github_repository_id}'"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

locals {
  pool = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}"

  # Who may act as each account. Branch and environment rules live in GitHub:
  # the production environment accepts deployments from main only (ci.md).
  ci_accounts = {
    tf-plan       = { who = "${local.pool}/attribute.repository_id/${var.github_repository_id}", about = "Read-only Terraform plans on pull requests" }
    ci-builder    = { who = "${local.pool}/attribute.ref/refs/heads/main", about = "Submits image builds from main" }
    deployer      = { who = "${local.pool}/attribute.ref/refs/heads/main", about = "Sets images and traffic on Cloud Run, from main" }
    tf-staging    = { who = "${local.pool}/attribute.ref/refs/heads/main", about = "Applies Terraform to staging, from main" }
    tf-production = { who = "${local.pool}/attribute.environment/production", about = "Applies Terraform to production, from the approved environment" }
  }
}

resource "google_service_account" "ci" {
  for_each     = local.ci_accounts
  project      = google_project.ops.project_id
  account_id   = each.key
  display_name = each.value.about
  depends_on   = [google_project_service.ops]
}

resource "google_service_account_iam_member" "github_acts_as" {
  for_each           = local.ci_accounts
  service_account_id = google_service_account.ci[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = each.value.who
}

# ---- tf-plan: reads staging, production and their state ----

locals {
  plan_roles = [
    "roles/viewer",
    "roles/iam.securityReviewer",              # reads IAM policies
    "roles/serviceusage.apiKeysViewer",        # reads the browser key's string
    "roles/serviceusage.serviceUsageConsumer", # the providers bill requests to the env project
  ]
}

resource "google_project_iam_member" "plan_reads_envs" {
  for_each = {
    for pair in setproduct(keys(local.envs), local.plan_roles) : "${pair[0]}/${pair[1]}" => {
      project = local.envs[pair[0]]
      role    = pair[1]
    }
  }
  project    = each.value.project
  role       = each.value.role
  member     = google_service_account.ci["tf-plan"].member
  depends_on = [google_project.env]
}

resource "google_storage_bucket_iam_member" "plan_reads_state" {
  bucket = google_storage_bucket.tfstate.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.ci["tf-plan"].member
}

# ---- ci-builder: submits builds in ops ----

resource "google_project_iam_member" "builder" {
  for_each = toset([
    "roles/cloudbuild.builds.editor",
    "roles/logging.viewer", # streams the build log back to the job
    "roles/serviceusage.serviceUsageConsumer",
  ])
  project = google_project.ops.project_id
  role    = each.value
  member  = google_service_account.ci["ci-builder"].member
}

resource "google_storage_bucket_iam_member" "builder_uploads_source" {
  bucket = google_storage_bucket.build_source.name
  role   = "roles/storage.objectAdmin"
  member = google_service_account.ci["ci-builder"].member
}

resource "google_service_account_iam_member" "builder_runs_as_cloud_build" {
  service_account_id = google_service_account.cloud_build.name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.ci["ci-builder"].member
}

resource "google_artifact_registry_repository_iam_member" "builder_reads_digests" {
  project    = google_project.ops.project_id
  location   = var.region
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.reader"
  member     = google_service_account.ci["ci-builder"].member
}

# ---- deployer: images and traffic in staging and production ----

locals {
  deploy_roles = [
    "roles/run.developer",
    "roles/iam.serviceAccountUser", # deploys a revision that runs as the service's own account
    "roles/monitoring.viewer",      # scripts/verify_rollout.py reads revision metrics
    "roles/serviceusage.serviceUsageConsumer",
  ]
}

resource "google_project_iam_member" "deployer" {
  for_each = {
    for pair in setproduct(keys(local.envs), local.deploy_roles) : "${pair[0]}/${pair[1]}" => {
      project = local.envs[pair[0]]
      role    = pair[1]
    }
  }
  project    = each.value.project
  role       = each.value.role
  member     = google_service_account.ci["deployer"].member
  depends_on = [google_project.env]
}

# ---- tf-staging, tf-production: own their env and its state prefix ----

resource "google_project_iam_member" "env_owner" {
  for_each   = local.envs
  project    = each.value
  role       = "roles/owner"
  member     = google_service_account.ci["tf-${each.key}"].member
  depends_on = [google_project.env]
}

resource "google_storage_bucket_iam_member" "env_lists_state" {
  for_each = local.envs
  bucket   = google_storage_bucket.tfstate.name
  role     = "roles/storage.legacyBucketReader"
  member   = google_service_account.ci["tf-${each.key}"].member
}

resource "google_storage_bucket_iam_member" "env_writes_own_state" {
  for_each = local.envs
  bucket   = google_storage_bucket.tfstate.name
  role     = "roles/storage.objectAdmin"
  member   = google_service_account.ci["tf-${each.key}"].member

  condition {
    title      = "env-${each.key}-only"
    expression = "resource.name.startsWith(\"projects/_/buckets/${google_storage_bucket.tfstate.name}/objects/env/${each.key}/\")"
  }
}

# The env stack's budget lives on the billing account, outside the project.
resource "google_billing_account_iam_member" "env_budgets" {
  for_each           = var.grant_budget_rights ? local.envs : {}
  billing_account_id = var.billing_account_id
  role               = "roles/billing.costsManager"
  member             = google_service_account.ci["tf-${each.key}"].member
}
