# This root's state lives in the bucket it creates. Pass the bucket at init:
#   terraform init -backend-config=bucket=OPS_PROJECT-tfstate
# A first bootstrap starts without this file, as the bucket doesn't exist yet (README.md).
terraform {
  backend "gcs" {
    prefix = "bootstrap"
  }
}
