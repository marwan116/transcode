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
  }
}

output "dead_letter_topics" {
  description = "Where messages land after max_delivery_attempts. Check them when a job stalls."
  value = {
    tasks    = google_pubsub_topic.tasks_dead_letter.name
    finalize = google_pubsub_topic.finalize_dead_letter.name
  }
}
