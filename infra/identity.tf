# Sign-in: Identity Platform emails one-time sign-in links and issues ID tokens,
# Firebase hosts the link handler, and the browser API key lets the UI and test users call it.

resource "google_firebase_project" "default" {
  provider   = google-beta
  project    = var.project_id
  depends_on = [google_project_service.apis]
}

resource "google_identity_platform_config" "default" {
  project = var.project_id

  # Where a sign-in link may return: the UI, and Firebase's handler.
  authorized_domains = [local.ui_host, "${var.project_id}.firebaseapp.com"]

  # Email link only: no passwords stored, and no OAuth client, which only the console can make.
  sign_in {
    email {
      enabled           = true
      password_required = false
    }
    # Off is also the default. Stated because Google returns it, and every plan would try to remove it.
    phone_number {
      enabled = false
    }
  }
  multi_tenant { # stated for the same reason
    allow_tenants = false
  }

  depends_on = [google_firebase_project.default]
}

# Public by design: it identifies the project to Identity Platform and unlocks nothing else.
resource "google_apikeys_key" "web" {
  name         = "transcode-web"
  display_name = "Transcode UI and test users (Identity Platform only)"

  restrictions {
    api_targets {
      service = "identitytoolkit.googleapis.com"
    }
    api_targets {
      service = "securetoken.googleapis.com"
    }
  }

  depends_on = [google_project_service.apis]
}

# Test users: the operator signs custom tokens as this account (scripts/users.py).
# It holds no roles; Identity Platform accepts tokens signed by any account in the project.
resource "google_service_account" "evals" {
  account_id   = "transcode-evals"
  display_name = "Signs custom tokens for eval test users"
}

data "google_client_openid_userinfo" "operator" {
  provider = google.identity
}

resource "google_service_account_iam_member" "operator_signs_as_evals" {
  service_account_id = google_service_account.evals.name
  role               = "roles/iam.serviceAccountTokenCreator"
  # The operator is a person on a laptop, or a service account in the pipeline.
  member = "${endswith(local.operator, ".gserviceaccount.com") ? "serviceAccount" : "user"}:${local.operator}"
}

locals {
  operator = var.operator_email != "" ? var.operator_email : data.google_client_openid_userinfo.operator.email
}
