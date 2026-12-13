output "raw_bucket" {
  description = "Uploads land here as {job}/source.mp4 (make upload, cloud eval)."
  value       = google_storage_bucket.raw.name
}

output "work_bucket" {
  description = "Segments, manifest, outputs and final MP4s (cloud evals)."
  value       = google_storage_bucket.work.name
}

output "image_repository" {
  description = "Artifact Registry path. Prefix for the app image tag."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "service_urls" {
  description = "Base URL of each Cloud Run service. Only the UI is public; the rest need an OIDC token."
  value = {
    splitter  = google_cloud_run_v2_service.splitter.uri
    worker    = google_cloud_run_v2_service.worker.uri
    finalizer = google_cloud_run_v2_service.finalizer.uri
    api       = google_cloud_run_v2_service.api.uri
    # The UI also answers on .uri, but sign-in and CORS allow only this address.
    ui = local.ui_origin
  }
}

output "dead_letter_subscriptions" {
  description = "Pull these to see messages that failed max_delivery_attempts times. Check them when a job stalls."
  value = {
    tasks    = google_pubsub_subscription.tasks_dead_letter_hold.name
    finalize = google_pubsub_subscription.finalize_dead_letter_hold.name
  }
}

output "gateway_url" {
  description = "The job API's public address (make upload, cloud evals, the UI). Calls need an Identity Platform ID token."
  value       = "https://${google_api_gateway_gateway.transcode.default_hostname}"
}

output "ui_url" {
  description = "Open this in a browser. Also the OAuth client's authorized JavaScript origin."
  value       = local.ui_origin
}

output "web_api_key" {
  description = "Browser API key for Identity Platform (make upload, cloud evals). The provider marks it sensitive; read it with output -raw."
  value       = google_apikeys_key.web.key_string
  sensitive   = true
}

output "evals_service_account" {
  description = "Signs custom tokens for test users (scripts/users.py)."
  value       = google_service_account.evals.email
}

output "oauth_redirect_uri" {
  description = "The OAuth client's authorized redirect URI (the sign-in client manual step)."
  value       = "https://${var.project_id}.firebaseapp.com/__/auth/handler"
}
