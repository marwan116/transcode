# Runbook for the learning project. Each target is one step in the current stage's runbook
# (docs/stages/03-jobs.md). PROJECT defaults to the active gcloud project.

PROJECT ?= $(shell gcloud config get-value project 2>/dev/null)
REGION  ?= us-central1
TAG     ?= $(shell git rev-parse --short HEAD)
TF      := terraform -chdir=infra
IMAGE   := $(REGION)-docker.pkg.dev/$(PROJECT)/transcode/app:$(TAG)
TF_VARS := -var project_id=$(PROJECT) -var region=$(REGION)

.PHONY: test test-cloud infra-init infra-plan infra-apply image deploy upload verify teardown

## Local
test:            ## Run the local evals (no GCP needed): pytest, then the UI's browser logic in node
	uv run pytest
	node --test 'evals/ui/*.test.mjs'

## Infrastructure (Terraform)
infra-init:      ## Download providers
	$(TF) init

infra-plan:      ## Show what would change (needs gcloud auth and PROJECT). Uses the same variables as infra-apply.
	$(TF) plan $(TF_VARS)

infra-apply:     ## First apply: creates buckets, topics, trigger, Firestore and services. The services run a placeholder image.
	$(TF) apply $(TF_VARS)

## Image and deploy
image:           ## Build the shared app image in Cloud Build and push it to Artifact Registry
	gcloud builds submit --project $(PROJECT) --config cloudbuild.yaml --substitutions _IMAGE=$(IMAGE) .

deploy: image    ## Point all four services at the new image
	$(TF) apply $(TF_VARS) -var image=$(IMAGE)

## Run a job and check it
upload:          ## Create a job through the API, then upload a synthetic test video with its policy. Prints the job ID.
	uv run python scripts/upload.py --api $$($(TF) output -raw api_url)

verify:          ## Check a job's outputs (every cloud eval). Usage: make verify JOB=j-1234567890
	@test -n "$(JOB)" || { echo "JOB is required: make verify JOB=<id printed by make upload>"; exit 1; }
	TRANSCODE_API_URL=$$($(TF) output -raw api_url) \
	TRANSCODE_RAW_BUCKET=$$($(TF) output -raw raw_bucket) \
	TRANSCODE_WORK_BUCKET=$$($(TF) output -raw work_bucket) \
	TRANSCODE_JOB_ID=$(JOB) uv run pytest -m cloud -v

test-cloud: verify ## Alias for verify

## Tear down (run when you are done, to stop any cost)
teardown:        ## Destroy every resource Terraform created
	$(TF) destroy $(TF_VARS)
