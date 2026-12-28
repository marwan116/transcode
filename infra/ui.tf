# Web UI: static files and /config.js, open to everyone. It holds no secrets and
# no data; every call it makes goes through the gateway with the user's ID token.

resource "google_service_account" "ui" {
  account_id   = "transcode-ui"
  display_name = "Transcode UI (no roles: serves static files)"
}

resource "google_cloud_run_v2_service" "ui" {
  name                = "transcode-ui" # local.ui_host is derived from this name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account                  = google_service_account.ui.email
    max_instance_request_concurrency = 80

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_ui_instances
    }

    containers {
      image = local.image

      resources {
        limits = {
          cpu    = "1"
          memory = "256Mi"
        }
        cpu_idle = true
      }

      env {
        name  = "GATEWAY_URL"
        value = "https://${google_api_gateway_gateway.transcode.default_hostname}"
      }
      env {
        name  = "FIREBASE_API_KEY"
        value = google_apikeys_key.web.key_string
      }
      env {
        name  = "FIREBASE_AUTH_DOMAIN"
        value = "${var.project_id}.firebaseapp.com"
      }
      env {
        name  = "FIREBASE_PROJECT_ID"
        value = var.project_id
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

resource "google_cloud_run_v2_service_iam_member" "anyone_opens_ui" {
  name     = google_cloud_run_v2_service.ui.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}
