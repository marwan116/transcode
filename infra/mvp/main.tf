# Stage 1 (MVP) resources. Read top to bottom: APIs, then storage and images,
# then identities, then the task flow (topics, subscription, worker), then budget.
#
# Naming: every resource uses the "transcode-" prefix so a teardown is easy to spot.

locals {
  worker_image = var.worker_image != "" ? var.worker_image : "us-docker.pkg.dev/cloudrun/container/hello"

  apis = [
    "cloudresourcemanager.googleapis.com", # the provider reads project metadata through it; see bootstrap in the runbook
    "run.googleapis.com",
    "pubsub.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "storage.googleapis.com",
    "iam.googleapis.com",
    "billingbudgets.googleapis.com",
  ]
}

# ---------------------------------------------------------------------------
# APIs. Each must be enabled before its resources can be created.
# ---------------------------------------------------------------------------

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

# ---------------------------------------------------------------------------
# Storage and images
# ---------------------------------------------------------------------------

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "transcode"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_storage_bucket" "work" {
  name                        = "${var.project_id}-transcode-work"
  location                    = var.region
  uniform_bucket_level_access = true
  # Lets terraform destroy remove the bucket even when it holds test outputs.
  force_destroy = true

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

# ---------------------------------------------------------------------------
# Identities. One service account per job, each with the fewest roles it needs.
# ---------------------------------------------------------------------------

resource "google_service_account" "worker" {
  account_id   = "transcode-worker"
  display_name = "Transcode worker (runs the Cloud Run service)"
}

resource "google_service_account" "push" {
  account_id   = "transcode-push"
  display_name = "Pub/Sub push caller (signs the OIDC token that invokes the worker)"
}

resource "google_storage_bucket_iam_member" "worker_objects" {
  bucket = google_storage_bucket.work.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.worker.email}"
}

# Pub/Sub's own service agent is a Google-managed account. It needs these roles to
# push with OIDC and to forward failed messages to the dead-letter topic.
data "google_project" "current" {}

locals {
  pubsub_agent = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_service_account_iam_member" "pubsub_mints_push_token" {
  service_account_id = google_service_account.push.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = local.pubsub_agent
}

# ---------------------------------------------------------------------------
# Task flow: tasks topic -> push subscription -> worker, with a dead-letter topic.
# ---------------------------------------------------------------------------

resource "google_pubsub_topic" "tasks" {
  name       = "transcode-tasks"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "dead_letter" {
  name       = "transcode-tasks-dlq"
  depends_on = [google_project_service.apis]
}

# Forwarding to the dead-letter topic needs publish rights on it.
resource "google_pubsub_topic_iam_member" "dead_letter_publisher" {
  topic  = google_pubsub_topic.dead_letter.name
  role   = "roles/pubsub.publisher"
  member = local.pubsub_agent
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
      image = local.worker_image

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
    }
  }

  depends_on = [google_project_service.apis]
}

# Only the push identity may call the worker. The worker is not public.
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
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = var.max_delivery_attempts
  }

  # The dead-letter forwarder needs to acknowledge messages on this subscription.
  depends_on = [google_pubsub_topic_iam_member.dead_letter_publisher]
}

resource "google_pubsub_subscription_iam_member" "dead_letter_subscriber" {
  subscription = google_pubsub_subscription.tasks_push.name
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}

# ---------------------------------------------------------------------------
# Cost guardrail. Created only when a billing account is given.
# ---------------------------------------------------------------------------

resource "google_billing_budget" "monthly" {
  count           = var.billing_account_id == "" ? 0 : 1
  billing_account = var.billing_account_id
  display_name    = "transcode-learning"

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.budget_amount_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }

  depends_on = [google_project_service.apis]
}
