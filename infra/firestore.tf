# Job state: one Firestore database for the stack. See docs/stages/03-jobs.md for the layout.

resource "google_firestore_database" "jobs" {
  name                    = "transcode"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  deletion_policy         = "DELETE" # teardown removes the database, not just Terraform's record of it
  delete_protection_state = "DELETE_PROTECTION_DISABLED"

  depends_on = [google_project_service.apis]
}

# A person's jobs, newest first: the job list and the limit check (libs/adapters, jobs.py).
resource "google_firestore_index" "jobs_by_owner" {
  database   = google_firestore_database.jobs.name
  collection = "jobs"

  fields {
    field_path = "owner"
    order      = "ASCENDING"
  }
  fields {
    field_path = "created_at"
    order      = "DESCENDING"
  }
}
