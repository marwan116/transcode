# Sign-in: Firebase hosts the sign-in handler, Identity Platform issues ID tokens,
# and the browser API key lets the UI and test users call it.

resource "google_firebase_project" "default" {
  provider   = google-beta
  project    = var.project_id
  depends_on = [google_project_service.apis]
}

resource "google_identity_platform_config" "default" {
  project = var.project_id

  # Where sign-in may start and return: the UI, and Firebase's handler.
  authorized_domains = [local.ui_host, "${var.project_id}.firebaseapp.com"]

  depends_on = [google_firebase_project.default]
}

# Off until the OAuth client exists: it needs the UI's URL, so it's made by hand after the first apply.
resource "google_identity_platform_default_supported_idp_config" "google" {
  count         = var.google_oauth_client_id != "" ? 1 : 0
  enabled       = true
  idp_id        = "google.com"
  client_id     = var.google_oauth_client_id
  client_secret = var.google_oauth_client_secret

  depends_on = [google_identity_platform_config.default]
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
  member             = "user:${data.google_client_openid_userinfo.operator.email}"
}
