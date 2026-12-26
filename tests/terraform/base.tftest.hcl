# Part 1 with 23 made-up apps against a pretend AWS.

mock_provider "aws" {
  source = "./mocks"
}

variables {
  apps_dir      = "./apps"
  bucket_prefix = "example"
  budget_emails = ["alarms@example.com"]
  aws_resources = { ring = { "lambda:InvokeFunction" = ["arn:aws:lambda:ap-south-1:000000000000:function:example"] } }
  github_subjects = { for app in [
    "accounts", "interfaces", "payments", "starter", "apps", "contacts", "organizations", "ting", "space-station", "stream",
    "hook", "ring", "calc", "present", "extend", "browser", "write", "commit", "remind", "dm", "connect", "briefcase", "waveform",
  ] : app => "repo:example/silicon-${app}:ref:refs/heads/main" }
}

run "base" {
  command = apply
  module {
    source = "../../terraform/production/1-base"
  }

  assert {
    condition     = length(output.for_cluster.roles) == 23 && length(output.for_cluster.practice_roles) == 23
    error_message = "Two roles per app: one for real, one for practice."
  }
  assert {
    condition     = output.for_cluster.hosts["space-station"] == "backend.spacestation.teamofsilicons.com"
    error_message = "The address comes from needs.yaml."
  }
  assert {
    condition     = length(output.dns_records) == 23
    error_message = "One certificate, so one DNS record, per address."
  }
  assert {
    condition     = output.buckets["briefcase"]["files"] == "example-production-briefcase-files" && output.practice_buckets["briefcase"]["files"] == "example-practice-briefcase-files"
    error_message = "Buckets are called <prefix>-<production or practice>-<app>-<name>."
  }
  assert {
    condition     = join(" ", output.for_cluster.door_cidrs) == "10.30.0.0/26 10.30.0.64/26"
    error_message = "Two small networks only for load balancers."
  }
  assert {
    condition     = join(" ", output.for_cluster.valkey_apps) == "space-station"
    error_message = "Valkey only for apps that ask for it."
  }
  assert {
    condition     = join(" ", output.for_cluster.called_apps) == "accounts" && output.for_cluster.quic_names["stream"] == "quic.stream.teamofsilicons.com"
    error_message = "What others call and Stream's extra name come from needs.yaml."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.watch.policy).Statement[0].Action == ["cloudwatch:ListMetrics", "cloudwatch:GetMetricData"]
    error_message = "The watching job may only read numbers."
  }
  assert {
    condition     = length(output.image_stores) == 24 && length(output.github_roles.build) == 23
    error_message = "One image store per app, one more for Calc's own worker image, and one build role per app."
  }
}

run "existing_bucket_stays_and_practice_never_sees_it" {
  command   = apply
  state_key = "existing" # a fresh start: buckets of the run before can't be removed, on purpose
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    existing_buckets = { briefcase = { files = { bucket = "example-bucket-of-today" } } }
  }
  assert {
    condition     = output.buckets["briefcase"]["files"] == "example-bucket-of-today" && output.buckets["briefcase"]["previews"] == "example-production-briefcase-previews"
    error_message = "An existing bucket stays, the others are new."
  }
  assert {
    condition     = !contains(values(output.practice_buckets["briefcase"]), "example-bucket-of-today")
    error_message = "Practice must not know the real bucket."
  }
}

run "right_without_a_target_is_refused" {
  command = plan
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    aws_resources = {}
  }
  expect_failures = [output.for_cluster]
}

run "star_in_github_subject_is_refused" {
  command = plan
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    github_subjects = { hook = "repo:example/*:ref:refs/heads/main" }
  }
  expect_failures = [var.github_subjects]
}

run "other_branch_is_refused" {
  command = plan
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    github_subjects = { hook = "repo:example/silicon-hook:ref:refs/heads/test" }
  }
  expect_failures = [var.github_subjects]
}
