# Job API: creates jobs with signed upload policies and reports their status.
# Private: Cloud Run checks the caller's identity token (Stage 4 puts a gateway in front).

resource "google_service_account" "api" {
  account_id   = "transcode-api"
  display_name = "Transcode API (runs the API service and signs storage URLs)"
}

resource "google_project_iam_member" "api_uses_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# No key file on Cloud Run: the API signs through IAM signBlob, as itself.
resource "google_service_account_iam_member" "api_signs_as_itself" {
  service_account_id = google_service_account.api.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_service_account.api.email}"
}

# A signed request acts with the signer's permissions: the upload policy creates
# the source object, and download URLs read the final MP4s.
resource "google_storage_bucket_iam_member" "api_signs_uploads" {
  bucket = google_storage_bucket.raw.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.api.email}"
}

resource "google_storage_bucket_iam_member" "api_signs_downloads" {
  bucket = google_storage_bucket.work.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.api.email}"
}

resource "google_cloud_run_v2_service" "api" {
  name                = "transcode-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # callers come from outside; the identity token is the gate
  deletion_protection = false

  template {
    service_account                  = google_service_account.api.email
    max_instance_request_concurrency = 80 # requests are small reads and writes, no ffmpeg

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_api_instances
    }

    containers {
      image = local.image

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      env {
        name  = "APP"
        value = "api"
      }
      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.jobs.name
      }
      env {
        name  = "RAW_BUCKET"
        value = google_storage_bucket.raw.name
      }
      env {
        name  = "WORK_BUCKET"
        value = google_storage_bucket.work.name
      }
    }
  }

  depends_on = [google_project_service.apis]
}
