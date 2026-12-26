# The files of the older programs on the small server.

mock_provider "aws" {
  source = "./mocks"
}

override_resource {
  target = aws_s3_bucket.files
  values = { arn = "arn:aws:s3:::example-files" }
}

variables {
  account_id = "000000000000"
  bucket     = "example-files"
}

run "read_and_write_but_never_delete" {
  command = apply
  module {
    source = "../../terraform/production/12-small-files"
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.files.policy).Statement : [s.Effect, flatten([s.Action]), s.Resource]] == [
      ["Allow", ["s3:ListBucket"], "arn:aws:s3:::example-files"],
      ["Allow", ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], "arn:aws:s3:::example-files/*"],
    ]
    error_message = "The server may list, read and write in this one bucket. It may not delete."
  }
  assert {
    condition = (aws_s3_bucket_public_access_block.files.block_public_acls && aws_s3_bucket_public_access_block.files.block_public_policy
    && aws_s3_bucket_public_access_block.files.ignore_public_acls && aws_s3_bucket_public_access_block.files.restrict_public_buckets)
    error_message = "The bucket stays private."
  }
  assert {
    condition     = aws_s3_bucket_versioning.files.versioning_configuration[0].status == "Enabled"
    error_message = "What is overwritten must be there to bring back."
  }
  assert {
    condition = (length(aws_s3_bucket_lifecycle_configuration.files.rule[0].expiration) == 0
    && aws_s3_bucket_lifecycle_configuration.files.rule[0].noncurrent_version_expiration[0].noncurrent_days == 30)
    error_message = "Only replaced versions go, after 30 days. Current files are never touched."
  }
}
