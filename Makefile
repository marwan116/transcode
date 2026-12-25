# Runbook for the learning project, run from a laptop against dev (docs/stages/05-delivery.md).
# staging and production change only through the release pipeline (.github/workflows/release.yml).
#
# Your IDs live in local.mk (gitignored; copy local.mk.example). Without it, PROJECT is the active
# gcloud project and images and state stay in it, as in Stages 1-4.

-include local.mk

ENV     ?= dev
PROJECT ?= $(shell gcloud config get-value project 2>/dev/null)
REGION  ?= us-central1
# The ops project holds the registry and the Terraform state (infra/bootstrap).
OPS_PROJECT ?= $(PROJECT)
# A tree with uncommitted changes gets a -dirty tag, so an image never claims a commit it isn't.
TAG     ?= $(shell git rev-parse HEAD)$(shell git diff --quiet HEAD -- || echo -dirty)
TF      := terraform -chdir=infra
REPO    := $(REGION)-docker.pkg.dev/$(OPS_PROJECT)/transcode
# Deploy order: consumers first (scripts/affected.py). Override to ship fewer, e.g. SERVICES=ui.
SERVICES ?= finalizer worker splitter api ui
TF_SA   := transcode-terraform@$(PROJECT).iam.gserviceaccount.com
TF_VARS := -var-file=env/$(ENV).tfvars -var project_id=$(PROJECT) -var region=$(REGION) \
  $(if $(filter dev,$(ENV)),-var terraform_service_account=$(TF_SA))
# After bootstrap, builds run in ops as its Cloud Build account, with source staged in its bucket.
BUILD_FLAGS := $(if $(filter-out $(PROJECT),$(OPS_PROJECT)), \
  --service-account projects/$(OPS_PROJECT)/serviceAccounts/transcode-cloud-build@$(OPS_PROJECT).iam.gserviceaccount.com \
  --gcs-source-staging-dir gs://$(OPS_PROJECT)-build-source/source)

.PHONY: test test-cloud bootstrap infra-init infra-plan infra-apply image deploy upload verify teardown

## Local
test:            ## Run the local evals (no GCP needed): pytest, then the UI's browser logic in node
	uv lock --check
	uv run pytest
	node --test 'evals/ui/*.test.mjs'

## Infrastructure (Terraform)
bootstrap:       ## Once per dev project: create transcode-terraform, the account Terraform acts as. Safe to rerun.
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

infra-init:      ## Point Terraform at ENV's state in the ops bucket. MIGRATE=1 moves a local state there first.
	$(TF) init $(if $(MIGRATE),-migrate-state,-reconfigure) \
	  -backend-config=bucket=$(OPS_PROJECT)-tfstate -backend-config=prefix=env/$(ENV)

infra-plan:      ## Show what would change in ENV. Uses the same variables as infra-apply.
	$(TF) plan $(TF_VARS)

infra-apply:     ## Create or update ENV's stack. A new service runs a placeholder image until make deploy.
	$(TF) apply $(TF_VARS)

## Images and deploy
image:           ## Build, check and push one image per service in SERVICES (Cloud Build)
	gcloud builds submit --project $(OPS_PROJECT) --config cloudbuild.yaml $(BUILD_FLAGS) \
	  --substitutions "_REPO=$(REPO),_TAG=$(TAG),_SERVICES=$(SERVICES)" .

deploy: image    ## Point each service in SERVICES at its new image, by digest. Terraform leaves the image alone.
	for s in $(SERVICES); do \
	  digest=$$(gcloud artifacts docker images describe $(REPO)/$$s:$(TAG) --project $(OPS_PROJECT) \
	    --format 'value(image_summary.digest)') && \
	  gcloud run deploy transcode-$$s --image $(REPO)/$$s@$$digest \
	    --region $(REGION) --project $(PROJECT) --quiet || exit 1; \
	done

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
teardown:        ## Destroy every resource Terraform created in ENV
	@test "$(ENV)" = dev || { echo "teardown runs on dev only"; exit 1; }
	$(TF) destroy $(TF_VARS)
