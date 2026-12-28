# Job API: creates jobs with signed upload policies and reports their status.
# Private: only the gateway may invoke it (gateway.tf), and the API trusts the user it names.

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
  ingress             = "INGRESS_TRAFFIC_ALL" # API Gateway calls from outside the VPC; the invoker role is the gate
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
      env {
        name  = "UI_ORIGIN"
        value = local.ui_origin
      }
    }
  }


  # The release pipeline sets the image and the traffic split (docs/stages/05-delivery/environments.md).
  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
      traffic,
      scaling, # Google fills in the service-level block; our limits are in template.scaling
      client,
      client_version,
    ]
  }
  depends_on = [google_project_service.apis]
}
