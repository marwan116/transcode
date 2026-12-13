# API Gateway: the public front door of the job API. It checks the caller's
# Identity Platform ID token, then calls the private API as transcode-gateway.

resource "google_service_account" "gateway" {
  account_id   = "transcode-gateway"
  display_name = "API Gateway (the only caller of the job API)"
}

resource "google_cloud_run_v2_service_iam_member" "gateway_invokes_api" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.gateway.email}"
}

resource "google_api_gateway_api" "transcode" {
  provider   = google-beta
  api_id     = "transcode"
  depends_on = [google_project_service.apis]
}

# Each gateway API is also a managed service, which must be enabled before the gateway serves it.
# The service exists only once a config is rolled out, so enable it after the config.
resource "google_project_service" "gateway_managed_service" {
  service            = google_api_gateway_api.transcode.managed_service
  disable_on_destroy = false
  depends_on         = [google_api_gateway_api_config.transcode]
}

# Configs can't change in place: a new one is made, the gateway moves to it, then the old one goes.
resource "google_api_gateway_api_config" "transcode" {
  provider             = google-beta
  api                  = google_api_gateway_api.transcode.api_id
  api_config_id_prefix = "transcode-"

  openapi_documents {
    document {
      path = "openapi.yaml"
      contents = base64encode(templatefile("${path.module}/openapi.yaml.tftpl", {
        service    = google_api_gateway_api.transcode.managed_service
        project_id = var.project_id
        api_url    = google_cloud_run_v2_service.api.uri
      }))
    }
  }

  gateway_config {
    backend_config {
      google_service_account = google_service_account.gateway.email
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "google_api_gateway_gateway" "transcode" {
  provider   = google-beta
  gateway_id = "transcode"
  api_config = google_api_gateway_api_config.transcode.id
  region     = var.region

  depends_on = [google_project_service.gateway_managed_service]
}
