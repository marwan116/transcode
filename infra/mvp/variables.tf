variable "project_id" {
  description = "GCP project ID for the throwaway learning project. Create the project and link billing first."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run, Artifact Registry and the work bucket."
  type        = string
  default     = "us-central1"
}

variable "worker_image" {
  description = <<-EOT
    Full image path for the worker, e.g. us-central1-docker.pkgs.dev/PROJECT/transcode/worker:TAG.
    Leave empty on the first apply, before the image exists. A placeholder image is used
    instead, and the second apply (after `make image`) points the service at the real one.
  EOT
  type        = string
  default     = ""
}

variable "max_worker_instances" {
  description = "Upper bound on worker instances. This caps spend, and also caps parallel transcodes."
  type        = number
  default     = 5
}

variable "max_delivery_attempts" {
  description = "Pub/Sub attempts before a task goes to the dead-letter topic."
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
