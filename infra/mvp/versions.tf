# Stage 1 (MVP): worker on Cloud Run, fed by Pub/Sub push. See docs/stages/01-mvp.md.
#
# State is local and gitignored (terraform.tfstate). That is fine for a throwaway
# project; move to a GCS backend if you want to learn about remote state.

terraform {
  required_version = ">= 1.6"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region

  # Billing budgets need a quota project. Send this project with every request,
  # so the budget call does not fall back to the local ADC quota project.
  user_project_override = true
  billing_project       = var.project_id
}
