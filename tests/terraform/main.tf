# Empty on purpose. The tests beside this file load the real folders in ../../terraform and need no AWS account:
#   terraform init && terraform test
terraform {
  required_version = ">= 1.11, < 2.0"
}
