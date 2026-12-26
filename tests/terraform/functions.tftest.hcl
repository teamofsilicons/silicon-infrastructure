# The two functions that Briefcase and Browser call. Any file can stand in for a zip.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.terraform_remote_state.base
  values = {
    outputs = {
      for_cluster = { name = "silicon-production", region = "ap-south-1", bucket_prefix = "example" }
      buckets     = { browser = { recordings = "example-production-browser-recordings" }, briefcase = { files = "example-production-briefcase-files" } }
    }
  }
}

variables {
  state_bucket = "example-terraform-state"
}

run "off_without_a_zip" {
  command = plan
  module {
    source = "../../terraform/production/5-functions"
  }
  assert {
    condition     = length(aws_lambda_function.function) == 0 && length(aws_s3_bucket.zips) == 0 && length(aws_iam_role.function) == 0
    error_message = "Nothing may be made before somebody names a zip."
  }
}

run "both" {
  command = apply
  module {
    source = "../../terraform/production/5-functions"
  }
  variables {
    zips = { briefcase = "mocks/aws.tfmock.hcl", browser = "mocks/aws.tfmock.hcl" }
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.function["briefcase"].policy, "s3:")
    error_message = "Briefcase's function gets addresses, and no right over any bucket."
  }
  assert {
    condition = jsondecode(aws_iam_role_policy.function["browser"].policy).Statement[1] == {
      Effect = "Allow", Action = ["s3:PutObject"], Resource = ["arn:aws:s3:::example-production-browser-recordings/recordings/*"]
    }
    error_message = "Browser's function may only add videos, and only in Browser's bucket."
  }
  assert {
    condition     = aws_s3_object.zip["browser"].key == "browser/${filesha256("mocks/aws.tfmock.hcl")}.zip"
    error_message = "New content needs a new name, or AWS keeps the old program."
  }
  assert {
    condition     = join(",", keys(output.aws_resources)) == "briefcase,browser"
    error_message = "The next step needs both addresses."
  }
}

run "one_alone" {
  command = plan
  module {
    source = "../../terraform/production/5-functions"
  }
  variables {
    zips = { briefcase = "mocks/aws.tfmock.hcl" }
  }
  assert {
    condition     = join(",", keys(aws_lambda_function.function)) == "briefcase"
    error_message = "One can come before the other."
  }
}

run "refuses_other_apps" {
  command = plan
  module {
    source = "../../terraform/production/5-functions"
  }
  variables {
    zips = { hook = "mocks/aws.tfmock.hcl" }
  }
  expect_failures = [var.zips]
}
