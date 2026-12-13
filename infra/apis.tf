# Project-wide pieces: APIs, the image to run, and the Google-managed service agents.
#
# Naming: every resource uses the "transcode-" prefix so a teardown is easy to spot.

locals {
  # Empty var.image on the first apply, before the registry holds an image.
  image = var.image != "" ? var.image : "us-docker.pkg.dev/cloudrun/container/hello"

  apis = [
    "cloudresourcemanager.googleapis.com", # the provider reads project metadata through it; see bootstrap in the runbook
    "run.googleapis.com",
    "pubsub.googleapis.com",
    "eventarc.googleapis.com",
    "firestore.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "storage.googleapis.com",
    "iam.googleapis.com",
    "billingbudgets.googleapis.com",
    "identitytoolkit.googleapis.com", # Identity Platform: sign-in and ID tokens
    "securetoken.googleapis.com",     # refreshes ID tokens in the browser
    "firebase.googleapis.com",        # hosts the sign-in handler at {project}.firebaseapp.com
    "apigateway.googleapis.com",
    "servicemanagement.googleapis.com", # API Gateway configs are managed services
    "servicecontrol.googleapis.com",
    "apikeys.googleapis.com",
    "iamcredentials.googleapis.com", # signJwt, for test users' custom tokens
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

# Google-managed accounts that act on our behalf. They need roles to push with
# OIDC, forward to dead-letter topics, and publish Cloud Storage events.
data "google_project" "current" {}

data "google_storage_project_service_account" "gcs" {
  depends_on = [google_project_service.apis]
}

locals {
  pubsub_agent = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"

  # Cloud Run's deterministic URL. The API's CORS origin and the sign-in domains
  # need the UI's address, and the UI needs the gateway, which needs the API.
  # Computing it here breaks that cycle.
  ui_host   = "transcode-ui-${data.google_project.current.number}.${var.region}.run.app"
  ui_origin = "https://${local.ui_host}"
}

# The push identity signs the OIDC token on every Pub/Sub push, to the worker and the finalizer.
resource "google_service_account" "push" {
  account_id   = "transcode-push"
  display_name = "Pub/Sub push caller (signs the OIDC token that invokes the worker and finalizer)"
}

resource "google_service_account_iam_member" "pubsub_mints_push_token" {
  service_account_id = google_service_account.push.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = local.pubsub_agent
}
