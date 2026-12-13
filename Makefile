# Runbook for the learning project. Each target is one step in the current stage's runbook
# (docs/stages/04-public.md). PROJECT defaults to the active gcloud project.

PROJECT ?= $(shell gcloud config get-value project 2>/dev/null)
REGION  ?= us-central1
TAG     ?= $(shell git rev-parse --short HEAD)
TF      := terraform -chdir=infra
IMAGE   := $(REGION)-docker.pkg.dev/$(PROJECT)/transcode/app:$(TAG)
TF_VARS := -var project_id=$(PROJECT) -var region=$(REGION)
TF_SA   := transcode-terraform@$(PROJECT).iam.gserviceaccount.com

.PHONY: test test-cloud bootstrap infra-init infra-plan infra-apply image deploy upload verify teardown

## Local
test:            ## Run the local evals (no GCP needed): pytest, then the UI's browser logic in node
	uv run pytest
	node --test 'evals/ui/*.test.mjs'

## Infrastructure (Terraform)
bootstrap:       ## Once per project: create transcode-terraform, the account Terraform acts as. Safe to rerun.
	gcloud services enable iam.googleapis.com iamcredentials.googleapis.com cloudresourcemanager.googleapis.com \
	  serviceusage.googleapis.com cloudbilling.googleapis.com --project $(PROJECT)
	gcloud iam service-accounts describe $(TF_SA) --project $(PROJECT) >/dev/null 2>&1 || \
	  gcloud iam service-accounts create transcode-terraform --project $(PROJECT) --display-name "Terraform (make infra-*)"
	@# A new account takes up to a minute to be visible to IAM, so the first grant retries.
	for try in 1 2 3 4 5 6 7 8 9 10 11 12; do \
	  gcloud projects add-iam-policy-binding $(PROJECT) --member serviceAccount:$(TF_SA) \
	    --role roles/owner --condition None >/dev/null 2>&1 && break; \
	  test $$try = 12 && { echo "granting Owner to $(TF_SA) failed; rerun make bootstrap"; exit 1; }; \
	  echo "waiting for $(TF_SA) to propagate…"; sleep 5; \
	done
	gcloud iam service-accounts add-iam-policy-binding $(TF_SA) --project $(PROJECT) \
	  --member user:$$(gcloud config get-value account) --role roles/iam.serviceAccountTokenCreator >/dev/null
	@# The budget lives on the billing account, outside the project, so it needs its own grant.
	billing=$$(gcloud billing projects describe $(PROJECT) --format 'value(billingAccountName)'); \
	  test -z "$$billing" || gcloud billing accounts add-iam-policy-binding $${billing#billingAccounts/} \
	  --member serviceAccount:$(TF_SA) --role roles/billing.costsManager >/dev/null

infra-init:      ## Download providers
	$(TF) init

infra-plan:      ## Show what would change (needs gcloud auth and PROJECT). Uses the same variables as infra-apply.
	$(TF) plan $(TF_VARS)

infra-apply:     ## Create or update the stack. On a fresh project the services run a placeholder image until make deploy.
	$(TF) apply $(TF_VARS)

## Image and deploy
image:           ## Build the shared app image in Cloud Build and push it to Artifact Registry
	gcloud builds submit --project $(PROJECT) --config cloudbuild.yaml --substitutions _IMAGE=$(IMAGE) .

deploy: image    ## Point all five services at the new image
	$(TF) apply $(TF_VARS) -var image=$(IMAGE)

## Run a job and check it
upload:          ## As a fresh test user, create a job through the gateway and upload a synthetic video. Prints JOB= OWNER=.
	uv run python scripts/upload.py \
	  --gateway $$($(TF) output -raw gateway_url) \
	  --api-key $$($(TF) output -raw web_api_key) \
	  --evals-sa $$($(TF) output -raw evals_service_account)

verify:          ## Run every cloud eval on a job. Usage: make verify JOB=j-… OWNER=eval-… (both printed by make upload)
	@test -n "$(JOB)" -a -n "$(OWNER)" || { echo "usage: make verify JOB=… OWNER=… (printed by make upload)"; exit 1; }
	TRANSCODE_GATEWAY_URL=$$($(TF) output -raw gateway_url) \
	TRANSCODE_UI_URL=$$($(TF) output -raw ui_url) \
	TRANSCODE_WEB_API_KEY=$$($(TF) output -raw web_api_key) \
	TRANSCODE_EVALS_SA=$$($(TF) output -raw evals_service_account) \
	TRANSCODE_RAW_BUCKET=$$($(TF) output -raw raw_bucket) \
	TRANSCODE_WORK_BUCKET=$$($(TF) output -raw work_bucket) \
	TRANSCODE_JOB_ID=$(JOB) TRANSCODE_JOB_OWNER=$(OWNER) uv run pytest -m cloud -v

test-cloud: verify ## Alias for verify

## Tear down (run when you are done, to stop any cost)
teardown:        ## Destroy every resource Terraform created
	$(TF) destroy $(TF_VARS)
