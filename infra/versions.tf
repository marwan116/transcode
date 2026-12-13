# Transcode stack: the pipeline, the job API behind API Gateway, and the web UI. See infra/SPEC.md.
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
    google-beta = { # API Gateway and Firebase
      source  = "hashicorp/google-beta"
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

# Reads who is running Terraform. The userinfo endpoint rejects the quota-project
# header that user_project_override adds, so this provider leaves it off.
provider "google" {
  alias   = "identity"
  project = var.project_id
  region  = var.region
}

provider "google-beta" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}
