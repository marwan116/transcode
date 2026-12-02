output "worker_url" {
  description = "Worker base URL. Pub/Sub pushes to <url>/tasks."
  value       = google_cloud_run_v2_service.worker.uri
}

output "tasks_topic" {
  description = "Topic that tasks are published to (scripts/mvp_publish.py --topic)."
  value       = google_pubsub_topic.tasks.name
}

output "work_bucket" {
  description = "Bucket for segments and outputs (scripts/mvp_publish.py --bucket and the cloud eval)."
  value       = google_storage_bucket.work.name
}

output "image_repository" {
  description = "Artifact Registry path. Prefix for the worker image tag."
  value       = "${var.region}-docker.pkgs.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "dead_letter_topic" {
  description = "Where tasks land after max_delivery_attempts. Check it when a job stalls."
  value       = google_pubsub_topic.dead_letter.name
}
