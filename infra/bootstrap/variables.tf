variable "ops_project_id" {
  description = "New project for the registry, state and CI accounts. Must be globally unique."
  type        = string
}

variable "staging_project_id" {
  description = "New project for staging. Must be globally unique."
  type        = string
}

variable "production_project_id" {
  description = "New project for production. Must be globally unique."
  type        = string
}

variable "dev_project_id" {
  description = "The existing laptop project (Stages 1-4). Bootstrap only lets it pull images from ops."
  type        = string
}

variable "billing_account_id" {
  description = "Billing account for the new projects (format 012345-ABCDEF-678901)."
  type        = string
}

variable "grant_budget_rights" {
  description = "Let tf-staging and tf-production manage their budget on the billing account."
  type        = bool
  default     = true
}

variable "github_repository_id" {
  description = "Numeric ID of the GitHub repository whose workflows may sign in: gh api repos/OWNER/NAME --jq .id"
  type        = string

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "Give the numeric ID, not owner/name."
  }
}

variable "region" {
  description = "Region of the registry and buckets. Same as the env stacks'."
  type        = string
  default     = "us-central1"
}
