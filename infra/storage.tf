# Image registry and the two buckets. Raw uploads get their own bucket because an
# Eventarc trigger filters Cloud Storage events by bucket only, not by path.

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "transcode"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_storage_bucket" "raw" {
  name                        = "${var.project_id}-transcode-raw"
  location                    = var.region # the Eventarc trigger must be in the bucket's location
  uniform_bucket_level_access = true
  force_destroy               = true # teardown works with uploads present

  # The browser posts uploads straight here with the signed policy.
  cors {
    origin          = [local.ui_origin]
    method          = ["POST"]
    response_header = ["Content-Type"]
    max_age_seconds = 3600
  }

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket" "work" {
  name                        = "${var.project_id}-transcode-work"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = true # teardown works with test outputs present

  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}
