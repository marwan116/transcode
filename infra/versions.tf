# Transcode stack: the pipeline, the job API behind API Gateway, and the web UI. See infra/SPEC.md.
#
# One stack for every env (dev, staging, production), each in its own project. State lives in
# the ops project's bucket under env/<name>; make infra-init and the release pipeline pass the
# bucket and prefix (docs/stages/05-delivery/environments.md).

terraform {
  required_version = ">= 1.6, < 2.0"

  backend "gcs" {}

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

# From a laptop (dev), Terraform acts as transcode-terraform, made once by make bootstrap. A service
# account can add Firebase without the console, where a person must first accept Firebase's terms.
# The pipeline already signs in as a service account (tf-staging, tf-production, tf-plan).
locals {
  terraform_sa = var.terraform_service_account != "" ? var.terraform_service_account : null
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
