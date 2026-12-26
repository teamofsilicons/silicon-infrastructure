# One app, looked at closely.

mock_provider "aws" {
  source = "./mocks"
}

variables {
  app               = "briefcase"
  environment       = "production"
  cluster_name      = "silicon-production"
  namespaces        = ["briefcase"]
  service_account   = "briefcase"
  bucket_prefix     = "example"
  browser_origins   = ["https://briefcase.teamofsilicons.com"]
  old_versions_days = 30
  files             = [{ name = "files", browser = true }, { name = "previews", browser = false }]
  only_migrate      = ["BRIEFCASE_OWNER_DATABASE_URL"]
}

run "app_with_files" {
  command = apply
  module {
    source = "../../terraform/modules/app"
  }

  assert {
    condition     = aws_iam_role.this.name == "silicon-production-briefcase"
    error_message = "Role names follow the contract."
  }
  assert {
    condition     = jsondecode(aws_iam_role.this.assume_role_policy).Statement[0].Condition.StringEquals["aws:RequestTag/kubernetes-service-account"] == "briefcase" && jsondecode(aws_iam_role.this.assume_role_policy).Statement[0].Condition.StringEquals["aws:RequestTag/kubernetes-namespace"] == ["briefcase"]
    error_message = "Only this app's own pods get the role."
  }
  assert {
    condition = toset(flatten([for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Effect == "Allow"])) == toset([
      "arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/production/briefcase/*",
      "arn:aws:s3:::example-production-briefcase-files", "arn:aws:s3:::example-production-briefcase-previews",
      "arn:aws:s3:::example-production-briefcase-files/*", "arn:aws:s3:::example-production-briefcase-previews/*",
    ])
    error_message = "Only the app's own secrets and buckets."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Effect == "Deny"] == [["arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/production/briefcase/BRIEFCASE_OWNER_DATABASE_URL"]]
    error_message = "The running server can't read the secret of the migrate job."
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.this.policy, "DeleteObjectVersion")
    error_message = "An app can't delete old versions of files."
  }
  assert {
    condition     = tolist(keys(aws_s3_bucket_cors_configuration.this)) == tolist(["files"])
    error_message = "Only buckets with `browser: true` can be reached from a website."
  }
  assert {
    condition     = alltrue([for c in aws_s3_bucket_cors_configuration.this : alltrue([for r in c.cors_rule : length(setsubtract(r.allowed_methods, ["GET", "HEAD", "PUT"])) == 0])])
    error_message = "Pages only read files and put them there."
  }
  assert {
    condition     = length(aws_s3_bucket_public_access_block.this) == 2 && alltrue([for b in aws_s3_bucket_public_access_block.this : b.block_public_acls && b.block_public_policy && b.ignore_public_acls && b.restrict_public_buckets])
    error_message = "Every bucket is private."
  }
  assert {
    condition     = length(aws_s3_bucket_versioning.this) == 2 && alltrue([for v in aws_s3_bucket_versioning.this : v.versioning_configuration[0].status == "Enabled"])
    error_message = "Every bucket keeps old versions."
  }
}

run "practice_has_no_way_to_the_real_things" {
  command   = apply
  state_key = "practice"
  module {
    source = "../../terraform/modules/app"
  }
  variables {
    environment     = "practice"
    namespaces      = ["briefcase", "briefcase-practice"]
    service_account = "briefcase-practice"
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.this.policy, "production")
    error_message = "The practice role must not name anything real."
  }
}

run "app_with_one_right_and_an_existing_bucket" {
  command   = apply
  state_key = "existing" # a fresh start: buckets of the run before can't be removed, on purpose
  module {
    source = "../../terraform/modules/app"
  }
  variables {
    app              = "ring"
    namespaces       = ["ring"]
    service_account  = "ring"
    files            = [{ name = "recordings", browser = false }]
    existing_buckets = { recordings = { bucket = "example-old", kms_key_arn = "arn:aws:kms:ap-south-1:000000000000:key/00000000-0000-0000-0000-000000000000" } }
    aws_rights       = { "lambda:InvokeFunction" = ["arn:aws:lambda:ap-south-1:000000000000:function:example"], "s3:RestoreObject" = ["*"] }
    only_migrate     = []
  }
  assert {
    condition     = length(aws_s3_bucket.this) == 0
    error_message = "An existing bucket is never managed here."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Sid == "Right0"] == [["arn:aws:lambda:ap-south-1:000000000000:function:example"]]
    error_message = "One right for one thing."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Sid == "Right1"] == [["arn:aws:s3:::example-old/*"]]
    error_message = "A right over files is always for the app's own bucket, also when somebody writes a star."
  }
}

run "deleted_for_good_and_kept_only_for_a_moment" {
  command   = apply
  state_key = "for-good"
  module {
    source = "../../terraform/modules/app"
  }
  variables {
    aws_rights        = { "s3:DeleteObjectVersion" = [], "s3:ListBucketVersions" = [] }
    delete_after_days = { previews = { "" = 1 } }
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Sid == "Right0"] == [["arn:aws:s3:::example-production-briefcase-files/*", "arn:aws:s3:::example-production-briefcase-previews/*"]]
    error_message = "Deleting old versions: only files in the app's own buckets."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Resource if s.Sid == "Right1"] == [["arn:aws:s3:::example-production-briefcase-files", "arn:aws:s3:::example-production-briefcase-previews"]]
    error_message = "Seeing old versions is a right over the bucket, not over the files in it."
  }
  assert {
    condition     = { for k, l in aws_s3_bucket_lifecycle_configuration.this : k => "${length(l.rule)} ${l.rule[0].noncurrent_version_expiration[0].noncurrent_days}" } == { files = "1 30", previews = "2 30" }
    error_message = "A rule of its own only for the bucket that has an end date."
  }
}
