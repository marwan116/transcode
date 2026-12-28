#!/usr/bin/env bash
# Sets up the GitHub side of the pipeline: Actions variables and the billing secret,
# the staging and production environments, and branch protection on main.
#
#   infra/bootstrap/github.sh OWNER/REPO [--dry-run]
#
# Run it after bootstrap is applied, signed in to gh as a repo admin; safe to rerun.
# Values come from bootstrap's outputs and bootstrap.tfvars. The person running it
# becomes production's reviewer. Needs a public repo, or a plan with these features.
set -euo pipefail

usage="usage: $0 OWNER/REPO [--dry-run]"
repo=${1:?$usage}
dry_run=${2:-}
[[ -z $dry_run || $dry_run == --dry-run ]] || { echo "$usage" >&2; exit 2; }
cd "$(dirname "$0")"

GITHUB_ACTIONS_APP=15368 # only GitHub Actions may report the ci-ok check

# tfvar NAME: a quoted value from bootstrap.tfvars.
tfvar() {
  local value
  value=$(sed -nE "s/^$1 *= *\"([^\"]+)\".*/\1/p" bootstrap.tfvars)
  [[ -n $value ]] || { echo "bootstrap.tfvars has no $1" >&2; return 1; }
  echo "$value"
}

set_variable() {
  echo "variable $1 = $2"
  [[ -n $dry_run ]] || gh variable set "$1" --body "$2" --repo "$repo"
}

set_billing_secret() {
  local billing
  billing=$(tfvar billing_account_id)
  echo "secret BILLING_ACCOUNT_ID = (hidden)"
  [[ -n $dry_run ]] || printf %s "$billing" | gh secret set BILLING_ACCOUNT_ID --repo "$repo"
}

# set_environment NAME REVIEWERS_JSON: deployments from main only.
set_environment() {
  echo "environment $1: main only, reviewers $2"
  [[ -z $dry_run ]] || return 0
  gh api -X PUT "repos/$repo/environments/$1" --input - >/dev/null <<JSON
{"reviewers": $2, "prevent_self_review": false,
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
  local policies="repos/$repo/environments/$1/deployment-branch-policies"
  gh api "$policies" --jq '.branch_policies[].name' | grep -qx main ||
    gh api -X POST "$policies" -f name=main -f type=branch >/dev/null
}

# Changes reach main only by a pull request with ci-ok green, admins included.
protect_main() {
  echo "branch main: pull request and ci-ok required"
  [[ -z $dry_run ]] || return 0
  gh api -X PUT "repos/$repo/branches/main/protection" --input - >/dev/null <<JSON
{"required_status_checks": {"strict": true, "checks": [{"context": "ci-ok", "app_id": $GITHUB_ACTIONS_APP}]},
 "enforce_admins": true,
 "required_pull_request_reviews": {"required_approving_review_count": 0},
 "restrictions": null, "allow_force_pushes": false, "allow_deletions": false}
JSON
}

# Read every value first, so a missing one stops the script before it changes anything.
repo_id=$(gh api "repos/$repo" --jq .id)
[[ $repo_id == "$(tfvar github_repository_id)" ]] ||
  { echo "$repo is not the repo bootstrap trusts (github_repository_id)" >&2; exit 1; }
tfvar billing_account_id >/dev/null
ops=$(tfvar ops_project_id)
staging=$(tfvar staging_project_id)
production=$(tfvar production_project_id)
images=$(terraform output -raw image_repository)
provider=$(terraform output -raw workload_identity_provider)
accounts=$(terraform output -json ci_service_accounts |
  jq -r 'to_entries[] | "SA_\(.key | ascii_upcase | gsub("-"; "_")) \(.value)"')
me=$(gh api user --jq .id)

# The approval rule comes before the variables that let the pipeline sign in.
set_environment staging '[]'
set_environment production "[{\"type\": \"User\", \"id\": $me}]"
protect_main

set_variable REGION "${images%%-docker.pkg.dev*}"
set_variable OPS_PROJECT "$ops"
set_variable STAGING_PROJECT "$staging"
set_variable PRODUCTION_PROJECT "$production"
set_variable WIF_PROVIDER "$provider"
while read -r name email; do set_variable "$name" "$email"; done <<<"$accounts"
set_billing_secret
