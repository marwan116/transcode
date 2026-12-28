# Worker: transcode-tasks -> push subscription -> worker, with a dead-letter topic.
# The worker that completes a job publishes FinalizeJob to finalize-jobs (finalizer.tf).

resource "google_service_account" "worker" {
  account_id   = "transcode-worker"
  display_name = "Transcode worker (runs the worker service)"
}

resource "google_storage_bucket_iam_member" "worker_objects" {
  bucket = google_storage_bucket.work.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.worker.email}"
}

resource "google_pubsub_topic_iam_member" "worker_publishes_finalize" {
  topic  = google_pubsub_topic.finalize.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_service_account.worker.email}"
}

resource "google_pubsub_topic" "tasks" {
  name       = "transcode-tasks"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "tasks_dead_letter" {
  name       = "transcode-tasks-dlq"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic_iam_member" "pubsub_forwards_to_tasks_dlq" {
  topic  = google_pubsub_topic.tasks_dead_letter.name
  role   = "roles/pubsub.publisher"
  member = local.pubsub_agent
}

resource "google_project_iam_member" "worker_uses_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.worker.email}"
}

resource "google_cloud_run_v2_service" "worker" {
  name                = "transcode-worker"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # Pub/Sub pushes from outside; the OIDC check is the gate
  deletion_protection = false

  template {
    service_account                  = google_service_account.worker.email
    timeout                          = "600s"
    max_instance_request_concurrency = 1 # one ffmpeg per instance keeps latency predictable

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_worker_instances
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
      env {
        name  = "FINALIZE_TOPIC"
        value = google_pubsub_topic.finalize.id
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

resource "google_cloud_run_v2_service_iam_member" "push_invokes_worker" {
  name     = google_cloud_run_v2_service.worker.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.push.email}"
}

resource "google_pubsub_subscription" "tasks_push" {
  name                 = "transcode-tasks-push"
  topic                = google_pubsub_topic.tasks.id
  ack_deadline_seconds = 600

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.worker.uri}/tasks"

    oidc_token {
      service_account_email = google_service_account.push.email
      audience              = google_cloud_run_v2_service.worker.uri
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.tasks_dead_letter.id
    max_delivery_attempts = var.max_delivery_attempts
  }

  depends_on = [google_pubsub_topic_iam_member.pubsub_forwards_to_tasks_dlq]
}

# The dead-letter forwarder acknowledges messages on the source subscription.
resource "google_pubsub_subscription_iam_member" "pubsub_acks_dead_lettered_tasks" {
  subscription = google_pubsub_subscription.tasks_push.name
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}

# A topic stores nothing, so dead-lettered messages need a subscription to be kept.
# Inspect with: gcloud pubsub subscriptions pull transcode-tasks-dlq-hold --limit 10
resource "google_pubsub_subscription" "tasks_dead_letter_hold" {
  name                       = "transcode-tasks-dlq-hold"
  topic                      = google_pubsub_topic.tasks_dead_letter.id
  message_retention_duration = "604800s" # 7 days, the maximum
  expiration_policy {
    ttl = "" # never expire, even when nobody pulls
  }
}
