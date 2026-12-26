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

run "no_restored_database_unless_asked" {
  command = plan
  module {
    source = "../../terraform/production/7-helper"
  }
  assert {
    condition     = length(aws_db_instance.restored) == 0 && output.restored_database == null
    error_message = "The restored copy is off until somebody names a snapshot."
  }
}

run "a_restored_copy_for_a_few_hours" {
  command = apply
  module {
    source = "../../terraform/production/7-helper"
  }
  variables {
    restored = { snapshot = "example-snapshot", type = "db.t4g.small", subnet_group = "example", firewall_group = "sg-00000000000000003" }
  }
  assert {
    condition     = aws_db_instance.restored[0].snapshot_identifier == "example-snapshot" && toset(aws_db_instance.restored[0].vpc_security_group_ids) == toset(["sg-00000000000000003"])
    error_message = "It comes from the named snapshot, behind the named firewall group."
  }
  assert {
    condition     = !aws_db_instance.restored[0].publicly_accessible
    error_message = "People's data: nobody may reach it from the internet."
  }
  assert {
    condition     = aws_db_instance.restored[0].skip_final_snapshot && aws_db_instance.restored[0].backup_retention_period == 0 && !aws_db_instance.restored[0].deletion_protection
    error_message = "Nothing of it may stay when this folder is destroyed."
  }
  assert {
    condition     = output.restored_database == "db.example.internal"
    error_message = "The helper needs its address."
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

run "no_secret_unless_named" {
  command = plan
  module {
    source = "../../terraform/production/7-helper"
  }
  variables {
    secret_arns = []
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.helper.policy).Statement : s.Sid] == ["Copies", "NoOtherSettings"]
    error_message = "Without a named secret it only adds copies."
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
