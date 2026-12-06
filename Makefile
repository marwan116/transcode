# Runbook for the learning project. Each target is one step in docs/stages/01-mvp.md.
# Set PROJECT to your GCP project ID (defaults to the active gcloud project).

PROJECT ?= $(shell gcloud config get-value project 2>/dev/null)
REGION  ?= us-central1
TAG     ?= $(shell git rev-parse --short HEAD)
TF      := terraform -chdir=infra/mvp
IMAGE   := $(REGION)-docker.pkg.dev/$(PROJECT)/transcode/worker:$(TAG)
TF_VARS := -var project_id=$(PROJECT) -var region=$(REGION)

.PHONY: test test-cloud infra-init infra-plan infra-apply image deploy publish verify teardown

## Local
test:            ## Run the local evals (no GCP needed)
	uv run pytest

## Infrastructure (Terraform)
infra-init:      ## Download providers
	$(TF) init

infra-plan:      ## Show what would change (needs gcloud auth and PROJECT). Uses the same variables as infra-apply.
	$(TF) plan $(TF_VARS)

infra-apply:     ## First apply: creates the registry, bucket and topics. The worker uses a placeholder image.
	$(TF) apply $(TF_VARS)

## Image and deploy
image:           ## Build the worker image in Cloud Build and push it to Artifact Registry
	gcloud builds submit --project $(PROJECT) --config cloudbuild.yaml --substitutions _IMAGE=$(IMAGE) .

deploy: image    ## Point the worker at the new image
	$(TF) apply $(TF_VARS) -var worker_image=$(IMAGE)

## Run a job and check it
publish:         ## Publish a synthetic test job. Prints the job ID.
	uv run python scripts/mvp_publish.py --project $(PROJECT) --bucket $$($(TF) output -raw work_bucket) --topic $$($(TF) output -raw tasks_topic)

verify:          ## Check the outputs of a job. Usage: make verify JOB=j-1234567890
	@test -n "$(JOB)" || { echo "JOB is required: make verify JOB=<id printed by make publish>"; exit 1; }
	TRANSCODE_WORK_BUCKET=$$($(TF) output -raw work_bucket) TRANSCODE_JOB_ID=$(JOB) uv run pytest -m cloud -v

test-cloud: verify ## Alias for verify

## Tear down (run when you are done, to stop any cost)
teardown:        ## Destroy every resource Terraform created
	$(TF) destroy $(TF_VARS) -var worker_image=$(IMAGE)
