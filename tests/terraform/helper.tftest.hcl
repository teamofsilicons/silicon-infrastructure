# The small server in the old region that reads the old databases on RDS.

mock_provider "aws" {
  source = "./mocks"
}

variables {
  region          = "us-east-1"
  subnet_id       = "subnet-00000000000000001"
  firewall_groups = ["sg-00000000000000001", "sg-00000000000000002"]
  secret_arns     = ["arn:aws:secretsmanager:us-east-1:000000000000:secret:one-AbCdEf"]
  bucket          = "example-backups"
  folder          = "move/databases"
}

run "may_do_only_its_work" {
  command = apply
  module {
    source = "../../terraform/production/7-helper"
  }
  assert {
    condition = { for s in jsondecode(aws_iam_role_policy.helper.policy).Statement : s.Sid => [s.Effect, s.Action, s.Resource] } == {
      Passwords       = ["Allow", ["secretsmanager:GetSecretValue"], ["arn:aws:secretsmanager:us-east-1:000000000000:secret:one-AbCdEf"]]
      Copies          = ["Allow", ["s3:PutObject", "s3:AbortMultipartUpload"], ["arn:aws:s3:::example-backups/move/databases/*"]]
      NoOtherSettings = ["Deny", ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"], ["*"]]
    }
    error_message = "It reads the named secrets, adds files to one folder, and nothing else."
  }
  assert {
    condition     = toset(aws_instance.helper.vpc_security_group_ids) == toset(var.firewall_groups)
    error_message = "Only the firewall groups that exist already."
  }
  assert {
    condition     = aws_instance.helper.root_block_device[0].encrypted && aws_instance.helper.metadata_options[0].http_tokens == "required"
    error_message = "People's data lies on its disk for a while, so the disk is encrypted."
  }
}

run "keys_only_when_named" {
  command = plan
  module {
    source = "../../terraform/production/7-helper"
  }
  variables {
    key_arns = ["arn:aws:kms:us-east-1:000000000000:key/00000000-0000-0000-0000-000000000000"]
  }
  assert {
    condition     = jsonencode([for s in jsondecode(aws_iam_role_policy.helper.policy).Statement : s.Resource if s.Sid == "Keys"]) == jsonencode([var.key_arns])
    error_message = "Only the named keys."
  }
}

run "refuses_all_secrets_at_once" {
  command = plan
  module {
    source = "../../terraform/production/7-helper"
  }
  variables {
    secret_arns = ["arn:aws:secretsmanager:us-east-1:000000000000:secret:*"]
  }
  expect_failures = [var.secret_arns]
}

run "refuses_the_whole_bucket" {
  command = plan
  module {
    source = "../../terraform/production/7-helper"
  }
  variables {
    folder = "/"
  }
  expect_failures = [var.folder]
}
