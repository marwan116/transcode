# production: applied by the release pipeline as tf-production, after approval. project_id
# and billing_account_id come from GitHub variables, as TF_VAR_project_id and TF_VAR_billing_account_id.
max_worker_instances    = 10
max_splitter_instances  = 3
max_api_instances       = 4
max_finalizer_instances = 3
budget_amount_usd       = 50
