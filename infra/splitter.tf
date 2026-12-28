# Splitter: an upload to the raw bucket -> Eventarc trigger -> splitter /upload.
# Eventarc delivers through a Pub/Sub topic and subscription it creates and manages.

resource "google_service_account" "splitter" {
  account_id   = "transcode-splitter"
  display_name = "Transcode splitter (runs the splitter service)"
}

resource "google_storage_bucket_iam_member" "splitter_reads_raw" {
  bucket = google_storage_bucket.raw.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.splitter.email}"
}

resource "google_storage_bucket_iam_member" "splitter_writes_work" {
  bucket = google_storage_bucket.work.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.splitter.email}"
}

resource "google_pubsub_topic_iam_member" "splitter_publishes_tasks" {
  topic  = google_pubsub_topic.tasks.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_service_account.splitter.email}"
}

resource "google_project_iam_member" "splitter_uses_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.splitter.email}"
}

resource "google_cloud_run_v2_service" "splitter" {
  name                = "transcode-splitter"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # Eventarc pushes from outside; the OIDC check is the gate
  deletion_protection = false

  template {
    service_account                  = google_service_account.splitter.email
    timeout                          = "600s"
    max_instance_request_concurrency = 1 # one source per instance: it's held on local disk

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_splitter_instances
    }

    containers {
      image = local.image

      resources {
        limits = {
          cpu    = "2"
          memory = "4Gi" # Cloud Run's disk is in memory, and the whole source is downloaded
        }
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
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.jobs.name
      }
      env {
        name  = "TASKS_TOPIC"
        value = google_pubsub_topic.tasks.id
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

# The trigger's identity: Eventarc signs the OIDC token as this account.
resource "google_service_account" "eventarc" {
  account_id   = "transcode-eventarc"
  display_name = "Eventarc caller (invokes the splitter on uploads)"
}

resource "google_project_iam_member" "eventarc_receives_events" {
  project = var.project_id
  role    = "roles/eventarc.eventReceiver"
  member  = "serviceAccount:${google_service_account.eventarc.email}"
}

resource "google_cloud_run_v2_service_iam_member" "eventarc_invokes_splitter" {
  name     = google_cloud_run_v2_service.splitter.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.eventarc.email}"
}

# Cloud Storage events reach Eventarc through Pub/Sub, published by the Cloud Storage service agent.
resource "google_project_iam_member" "gcs_publishes_events" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs.email_address}"
}

# Enabling the Eventarc API returns before its service agent's permissions have
# propagated, and a trigger created in that window fails. Wait once after enabling.
resource "time_sleep" "eventarc_agent_ready" {
  create_duration = "90s"
  triggers = {
    api = google_project_service.apis["eventarc.googleapis.com"].id
  }
}

resource "google_eventarc_trigger" "uploads" {
  name            = "transcode-uploads"
  location        = var.region
  service_account = google_service_account.eventarc.email

  matching_criteria {
    attribute = "type"
    value     = "google.cloud.storage.object.v1.finalized"
  }
  matching_criteria {
    attribute = "bucket"
    value     = google_storage_bucket.raw.name
  }

  destination {
    cloud_run_service {
      service = google_cloud_run_v2_service.splitter.name
      region  = var.region
      path    = "/upload"
    }
  }

  # Trigger creation fails until the agent can publish and the caller can receive.
  depends_on = [
    google_project_iam_member.gcs_publishes_events,
    google_project_iam_member.eventarc_receives_events,
    time_sleep.eventarc_agent_ready,
  ]
}
