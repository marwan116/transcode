# Finalizer: finalize-jobs -> push subscription -> finalizer /finalize, with a dead-letter topic.

resource "google_service_account" "finalizer" {
  account_id   = "transcode-finalizer"
  display_name = "Transcode finalizer (runs the finalizer service)"
}

resource "google_storage_bucket_iam_member" "finalizer_objects" {
  bucket = google_storage_bucket.work.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.finalizer.email}"
}

resource "google_pubsub_topic" "finalize" {
  name       = "finalize-jobs"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "finalize_dead_letter" {
  name       = "finalize-jobs-dlq"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic_iam_member" "pubsub_forwards_to_finalize_dlq" {
  topic  = google_pubsub_topic.finalize_dead_letter.name
  role   = "roles/pubsub.publisher"
  member = local.pubsub_agent
}

resource "google_project_iam_member" "finalizer_uses_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.finalizer.email}"
}

resource "google_cloud_run_v2_service" "finalizer" {
  name                = "transcode-finalizer"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # Pub/Sub pushes from outside; the OIDC check is the gate
  deletion_protection = false

  template {
    service_account                  = google_service_account.finalizer.email
    timeout                          = "600s"
    max_instance_request_concurrency = 1

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_finalizer_instances
    }

    containers {
      image = local.image

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
      }

      env {
        name  = "WORK_BUCKET"
        value = google_storage_bucket.work.name
      }
      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.jobs.name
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

resource "google_cloud_run_v2_service_iam_member" "push_invokes_finalizer" {
  name     = google_cloud_run_v2_service.finalizer.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.push.email}"
}

resource "google_pubsub_subscription" "finalize_push" {
  name                 = "finalize-jobs-push"
  topic                = google_pubsub_topic.finalize.id
  ack_deadline_seconds = 600

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.finalizer.uri}/finalize"

    oidc_token {
      service_account_email = google_service_account.push.email
      audience              = google_cloud_run_v2_service.finalizer.uri
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.finalize_dead_letter.id
    max_delivery_attempts = var.max_delivery_attempts
  }

  depends_on = [google_pubsub_topic_iam_member.pubsub_forwards_to_finalize_dlq]
}

# The dead-letter forwarder acknowledges messages on the source subscription.
resource "google_pubsub_subscription_iam_member" "pubsub_acks_dead_lettered_finalize" {
  subscription = google_pubsub_subscription.finalize_push.name
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}

# A topic stores nothing, so dead-lettered messages need a subscription to be kept.
# Inspect with: gcloud pubsub subscriptions pull finalize-jobs-dlq-hold --limit 10
resource "google_pubsub_subscription" "finalize_dead_letter_hold" {
  name                       = "finalize-jobs-dlq-hold"
  topic                      = google_pubsub_topic.finalize_dead_letter.id
  message_retention_duration = "604800s" # 7 days, the maximum
  expiration_policy {
    ttl = "" # never expire, even when nobody pulls
  }
}
