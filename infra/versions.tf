# Transcode stack: splitter, worker and finalizer on Cloud Run. See infra/SPEC.md.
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
    time = {
      source  = "hashicorp/time"
      version = "~> 0.12"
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
