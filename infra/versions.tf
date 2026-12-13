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

# Terraform acts as transcode-terraform, made once by make bootstrap. A service account
# can add Firebase without the console, where a person must first accept Firebase's terms.
locals {
  terraform_sa = "transcode-terraform@${var.project_id}.iam.gserviceaccount.com"
}

provider "google" {
  project                     = var.project_id
  region                      = var.region
  impersonate_service_account = local.terraform_sa

  # Billing budgets need a quota project. Send this project with every request,
  # so the budget call does not fall back to the local ADC quota project.
  user_project_override = true
  billing_project       = var.project_id
}

# Reads the person running Terraform, not the account it acts as, so the person can make
# test users. It also leaves off the quota-project header, which the userinfo endpoint rejects.
provider "google" {
  alias   = "identity"
  project = var.project_id
  region  = var.region
}

provider "google-beta" {
  project                     = var.project_id
  region                      = var.region
  impersonate_service_account = local.terraform_sa
  user_project_override       = true
  billing_project             = var.project_id
}
