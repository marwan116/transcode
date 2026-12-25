output "image_repository" {
  description = "Registry every env pulls from. make and the release pipeline push here."
  value       = "${var.region}-docker.pkg.dev/${var.ops_project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "state_bucket" {
  description = "Terraform state for every env, under env/<name>/; bootstrap's own under bootstrap/."
  value       = google_storage_bucket.tfstate.name
}

output "build_source_bucket" {
  description = "gcloud builds submit stages the source here (--gcs-source-staging-dir)."
  value       = google_storage_bucket.build_source.name
}

output "cloud_build_service_account" {
  description = "Builds run as this account (--service-account)."
  value       = google_service_account.cloud_build.email
}

output "workload_identity_provider" {
  description = "Set as the GitHub variable WIF_PROVIDER."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "ci_service_accounts" {
  description = "Set as GitHub variables: SA_TF_PLAN, SA_CI_BUILDER, SA_DEPLOYER, SA_TF_STAGING, SA_TF_PRODUCTION."
  value       = { for name, account in google_service_account.ci : name => account.email }
}
