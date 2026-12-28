#!/usr/bin/env bash
# Creates the empty state files of staging and production in the ops bucket.
#
#   infra/bootstrap/init-states.sh OPS_PROJECT
#
# The first init of an env writes its empty state. The PR plan runs as tf-plan, which may only
# read state, so a person does that first init here. Safe to rerun: existing state is kept.
set -euo pipefail

ops=${1:?usage: $0 OPS_PROJECT}
infra=$(cd "$(dirname "$0")/.." && pwd)

# A throwaway data dir, so your checkout stays pointed at dev.
TF_DATA_DIR=$(mktemp -d)
export TF_DATA_DIR
trap 'rm -rf "$TF_DATA_DIR"' EXIT

for env in staging production; do
  terraform -chdir="$infra" init -input=false -reconfigure -lockfile=readonly \
    -backend-config="bucket=$ops-tfstate" -backend-config="prefix=env/$env" >/dev/null
  echo "$env: state ready in gs://$ops-tfstate/env/$env/"
done
