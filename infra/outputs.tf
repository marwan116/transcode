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
  description = "Base URL of each Cloud Run service. None is public: each needs an OIDC token."
  value = {
    splitter  = google_cloud_run_v2_service.splitter.uri
    worker    = google_cloud_run_v2_service.worker.uri
    finalizer = google_cloud_run_v2_service.finalizer.uri
    api       = google_cloud_run_v2_service.api.uri
  }
}

output "dead_letter_subscriptions" {
  description = "Pull these to see messages that failed max_delivery_attempts times. Check them when a job stalls."
  value = {
    tasks    = google_pubsub_subscription.tasks_dead_letter_hold.name
    finalize = google_pubsub_subscription.finalize_dead_letter_hold.name
  }
}

output "api_url" {
  description = "Base URL of the job API (make upload, cloud evals). Call it with gcloud auth print-identity-token."
  value       = google_cloud_run_v2_service.api.uri
}
