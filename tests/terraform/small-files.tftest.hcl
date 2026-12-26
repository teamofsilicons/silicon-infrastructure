# The files of the older programs on the small server.

mock_provider "aws" {
  source = "./mocks"
}

mock_provider "aws" {
  alias  = "virginia"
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

run "closed_without_an_address" {
  command = apply
  module {
    source = "../../terraform/production/12-small-files"
  }
  assert {
    condition     = length(aws_acm_certificate.address) == 0 && length(aws_cloudfront_distribution.address) == 0
    error_message = "Without an address nothing may be made for it."
  }
  assert {
    condition     = [for s in jsondecode(aws_s3_bucket_policy.files.policy).Statement : "${s.Effect} ${s.Sid}"] == ["Deny OnlyEncryptedConnections"]
    error_message = "Nobody gets in from outside."
  }
}

run "only_the_certificate_first" {
  command = apply
  module {
    source = "../../terraform/production/12-small-files"
  }
  variables {
    address = "files.example.com"
  }
  assert {
    condition     = length(aws_acm_certificate.address) == 1 && length(aws_cloudfront_distribution.address) == 0 && length(jsondecode(aws_s3_bucket_policy.files.policy).Statement) == 1
    error_message = "An address alone doesn't open anything."
  }
}

run "one_address_reads_single_files" {
  command = apply
  module {
    source = "../../terraform/production/12-small-files"
  }
  variables {
    address = "files.example.com"
    open    = true
  }
  override_resource {
    target = aws_cloudfront_distribution.address
    values = { arn = "arn:aws:cloudfront::000000000000:distribution/EXAMPLE", domain_name = "example.cloudfront.net" }
  }
  assert {
    condition = [for s in jsondecode(aws_s3_bucket_policy.files.policy).Statement : [s.Effect, s.Principal.Service, s.Action, s.Resource, s.Condition.StringEquals["AWS:SourceArn"]] if s.Effect == "Allow"] == [
      ["Allow", "cloudfront.amazonaws.com", "s3:GetObject", "arn:aws:s3:::example-files/*", "arn:aws:cloudfront::000000000000:distribution/EXAMPLE"]
    ]
    error_message = "Only our own address may read, single files only: no list, no older versions."
  }
  assert {
    condition     = aws_s3_bucket_public_access_block.files.block_public_policy && aws_s3_bucket_public_access_block.files.restrict_public_buckets
    error_message = "The bucket itself stays closed."
  }
  assert {
    condition     = aws_cloudfront_distribution.address[0].default_cache_behavior[0].viewer_protocol_policy == "redirect-to-https" && aws_cloudfront_origin_access_control.address[0].signing_behavior == "always"
    error_message = "Encrypted, and every request to the bucket is signed."
  }
  assert {
    condition     = [for r in aws_s3_bucket_cors_configuration.files[0].cors_rule : [r.allowed_methods, r.allowed_origins]] == [[toset(["GET", "HEAD"]), toset(["*"])]]
    error_message = "Browsers get an answer to their question before a call, and may only read."
  }
}

run "refuses_to_open_nothing" {
  command = plan
  module {
    source = "../../terraform/production/12-small-files"
  }
  variables {
    open = true
  }
  expect_failures = [var.open]
}
