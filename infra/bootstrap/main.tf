# Bootstrap: the ops project and everything the environments share. Applied once, by a person.
#
# Makes:
#   - the ops, staging and production projects (dev is the existing laptop project);
#   - in ops: the image registry, the Terraform state bucket, the build-source bucket,
#     the Cloud Build account, and the CI accounts that GitHub Actions signs in as;
#   - the Workload Identity pool that trades a GitHub job's OIDC token for those accounts;
#   - each env's Cloud Run agent as a reader of the registry, so every env pulls the same images.
# See docs/stages/05-delivery/environments.md and ci.md.

terraform {
  required_version = ">= 1.6, < 2.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
    google-beta = { # Cloud Run service identity
      source  = "hashicorp/google-beta"
      version = "~> 6.0"
    }
  }
}

# API requests count against dev's quota: it already exists, and ops doesn't until this stack makes it.
# This doesn't change which project or billing account pays for the resources.
provider "google" {
  region                = var.region
  billing_project       = var.dev_project_id
  user_project_override = true
}

provider "google-beta" {
  region                = var.region
  billing_project       = var.dev_project_id
  user_project_override = true
}

locals {
  envs = {
    staging    = var.staging_project_id
    production = var.production_project_id
  }
  # Every env pulls images from ops, dev included.
  all_envs = merge(local.envs, { dev = var.dev_project_id })

  ops_apis = [
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "logging.googleapis.com",
    "serviceusage.googleapis.com",
    "storage.googleapis.com",
    "sts.googleapis.com", # trades GitHub's token for a Google one
  ]
  # The env stack enables the rest itself; these let its Terraform account start.
  env_apis = [
    "cloudbilling.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "run.googleapis.com", # creates the Cloud Run agent that pulls images
    "serviceusage.googleapis.com",
  ]
}

# ---- projects ----

resource "google_project" "ops" {
  project_id      = var.ops_project_id
  name            = "transcode-ops"
  billing_account = var.billing_account_id
  deletion_policy = "PREVENT"
}

resource "google_project" "env" {
  for_each        = local.envs
  project_id      = each.value
  name            = "transcode-${each.key}"
  billing_account = var.billing_account_id
  deletion_policy = each.key == "production" ? "PREVENT" : "DELETE"
}

resource "google_project_service" "ops" {
  for_each           = toset(local.ops_apis)
  project            = google_project.ops.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_project_service" "env" {
  for_each = {
    for pair in setproduct(keys(local.envs), local.env_apis) : "${pair[0]}/${pair[1]}" => {
      project = local.envs[pair[0]]
      service = pair[1]
    }
  }
  project            = each.value.project
  service            = each.value.service
  disable_on_destroy = false
  depends_on         = [google_project.env]
}

# ---- images ----

resource "google_artifact_registry_repository" "images" {
  project       = google_project.ops.project_id
  location      = var.region
  repository_id = "transcode"
  format        = "DOCKER"

  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 20
    }
  }
  cleanup_policies {
    id     = "delete-old-untagged"
    action = "DELETE"
    condition {
      tag_state  = "UNTAGGED"
      older_than = "2592000s" # 30 days
    }
  }

  depends_on = [google_project_service.ops]
}

resource "google_project_service_identity" "run_agent" {
  provider   = google-beta
  for_each   = local.all_envs
  project    = each.value
  service    = "run.googleapis.com"
  depends_on = [google_project_service.env]
}

resource "google_artifact_registry_repository_iam_member" "env_pulls" {
  for_each   = local.all_envs
  project    = google_project.ops.project_id
  location   = var.region
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_project_service_identity.run_agent[each.key].email}"
}

# ---- state ----

resource "google_storage_bucket" "tfstate" {
  project                     = google_project.ops.project_id
  name                        = "${var.ops_project_id}-tfstate"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true # an older state can be restored after a bad apply
  }
  lifecycle_rule {
    condition {
      num_newer_versions = 20
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.ops]
}

# ---- builds ----

# gcloud builds submit uploads the source here, so CI needs no rights on a default bucket.
resource "google_storage_bucket" "build_source" {
  project                     = google_project.ops.project_id
  name                        = "${var.ops_project_id}-build-source"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.ops]
}

# Builds run as this account, which can push images and write logs, and nothing else.
resource "google_service_account" "cloud_build" {
  project      = google_project.ops.project_id
  account_id   = "transcode-cloud-build"
  display_name = "Runs Cloud Build for the service images"
  depends_on   = [google_project_service.ops]
}

resource "google_artifact_registry_repository_iam_member" "cloud_build_pushes" {
  project    = google_project.ops.project_id
  location   = var.region
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.cloud_build.member
}

resource "google_project_iam_member" "cloud_build_logs" {
  project = google_project.ops.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.cloud_build.member
}

resource "google_storage_bucket_iam_member" "cloud_build_reads_source" {
  bucket = google_storage_bucket.build_source.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.cloud_build.member
}
