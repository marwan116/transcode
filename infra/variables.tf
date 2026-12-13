variable "project_id" {
  description = "GCP project ID for the throwaway learning project. Create the project and link billing first."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run, Artifact Registry, both buckets and the Eventarc trigger."
  type        = string
  default     = "us-central1"
}

variable "image" {
  description = <<-EOT
    Full image path shared by all three services, e.g. us-central1-docker.pkg.dev/PROJECT/transcode/app:TAG.
    Leave empty on the first apply, before the image exists: a placeholder image is used, and
    `make deploy` points the services at the real one.
  EOT
  type        = string
  default     = ""
}

variable "max_worker_instances" {
  description = "Upper bound on worker instances. Caps spend and parallel transcodes."
  type        = number
  default     = 5
}

variable "max_splitter_instances" {
  description = "Upper bound on splitter instances: one upload per instance."
  type        = number
  default     = 2
}

variable "max_ui_instances" {
  description = "Upper bound on UI instances. It serves only static files."
  type        = number
  default     = 2
}

variable "google_oauth_client_id" {
  description = "OAuth client ID for Google sign-in, from the console (docs/stages/04-public.md). Empty leaves Google sign-in off."
  type        = string
  default     = ""
}

variable "google_oauth_client_secret" {
  description = "The OAuth client's secret. Kept only in the gitignored terraform.tfvars."
  type        = string
  default     = ""
  sensitive   = true
}

variable "max_api_instances" {
  description = "Upper bound on API instances. Each serves up to 80 requests at once."
  type        = number
  default     = 2
}

variable "max_finalizer_instances" {
  description = "Upper bound on finalizer instances: one job per instance."
  type        = number
  default     = 2
}

variable "max_delivery_attempts" {
  description = "Pub/Sub attempts before a task or FinalizeJob goes to its dead-letter topic."
  type        = number
  default     = 5
}

variable "billing_account_id" {
  description = "Billing account ID (format 012345-ABCDEF-678901). Empty skips the budget alert."
  type        = string
  default     = ""
}

variable "budget_amount_usd" {
  description = "Monthly budget in USD. Alerts fire at 50%, 90% and 100%."
  type        = number
  default     = 20
}
