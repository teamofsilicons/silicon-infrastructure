# The place where the website for developers puts large files for a day.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.aws_iam_openid_connect_provider.vercel
  values = { arn = "arn:aws:iam::000000000000:oidc-provider/oidc.vercel.com/example-team" }
}
override_resource {
  target = aws_s3_bucket.uploads
  values = { arn = "arn:aws:s3:::example-uploads" }
}

variables {
  account_id = "000000000000"
  bucket     = "example-uploads"
  team       = "example-team"
  project    = "example-project"
  website    = "https://example.com"
}

run "one_website_one_folder_one_day" {
  command = apply
  module {
    source = "../../terraform/production/11-uploads"
  }
  assert {
    condition = jsondecode(aws_iam_role.website.assume_role_policy).Statement[0].Condition == {
      StringEquals = {
        "oidc.vercel.com/example-team:aud" = "https://vercel.com/example-team"
        "oidc.vercel.com/example-team:sub" = "owner:example-team:project:example-project:environment:production"
      }
    }
    error_message = "Only the live version of this one project may use the role."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.website.policy).Statement : [s.Effect, s.Action, s.Resource]] == [
      ["Allow", ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"], "arn:aws:s3:::example-uploads/incoming/*"]
    ]
    error_message = "The role may store, read and delete below incoming/, nothing else."
  }
  assert {
    condition = (aws_s3_bucket_public_access_block.uploads.block_public_acls && aws_s3_bucket_public_access_block.uploads.block_public_policy
    && aws_s3_bucket_public_access_block.uploads.ignore_public_acls && aws_s3_bucket_public_access_block.uploads.restrict_public_buckets)
    error_message = "The bucket stays private."
  }
  assert {
    condition     = [for r in aws_s3_bucket_lifecycle_configuration.uploads.rule : "${r.status} ${r.expiration[0].days} ${r.abort_incomplete_multipart_upload[0].days_after_initiation}"] == ["Enabled 1 1"]
    error_message = "Everything goes after a day, also uploads that were never finished."
  }
  assert {
    condition     = [for r in aws_s3_bucket_cors_configuration.uploads.cors_rule : [r.allowed_methods, r.allowed_origins]] == [[toset(["PUT"]), toset(["https://example.com"])]]
    error_message = "Browsers may only store, and only from the one website."
  }
}

run "no_star_in_the_project" {
  command = plan
  module {
    source = "../../terraform/production/11-uploads"
  }
  variables {
    project = "*"
  }
  expect_failures = [var.project]
}
