# Part 1 with 22 made-up apps against a pretend AWS.

mock_provider "aws" {
  source = "./mocks"
}

variables {
  apps_dir      = "./apps"
  bucket_prefix = "example"
  budget_emails = ["alarms@example.com"]
  aws_resources = { ring = { "lambda:InvokeFunction" = ["arn:aws:lambda:ap-south-1:000000000000:function:example"] } }
  github_subjects = { for app in [
    "accounts", "interfaces", "payments", "starter", "apps", "contacts", "organizations", "ting", "stream",
    "hook", "ring", "calc", "present", "extend", "browser", "write", "commit", "remind", "dm", "connect", "briefcase", "waveform",
  ] : app => "repo:example/silicon-${app}:ref:refs/heads/main" }
}

run "base" {
  command = apply
  module {
    source = "../../terraform/production/1-base"
  }

  assert {
    condition     = length(output.for_cluster.roles) == 22 && length(output.for_cluster.practice_roles) == 22
    error_message = "Two roles per app: one for real, one for practice."
  }
  assert {
    condition     = output.for_cluster.hosts["stream"] == "backend.on-air.teamofsilicons.com"
    error_message = "The address comes from needs.yaml."
  }
  assert {
    condition     = length(output.dns_records) == 22
    error_message = "One certificate, so one DNS record, per address."
  }
  assert {
    condition     = output.buckets["briefcase"]["files"] == "example-production-briefcase-files" && output.practice_buckets["briefcase"]["files"] == "example-practice-briefcase-files"
    error_message = "Buckets are called <prefix>-<production or practice>-<app>-<name>."
  }
  assert {
    condition     = join(" ", output.for_cluster.door_cidrs) == "10.30.0.0/26 10.30.0.64/26 10.30.0.128/26" && join(" ", output.for_cluster.data_cidrs) == "10.30.10.0/24 10.30.11.0/24 10.30.12.0/24"
    error_message = "Three small networks only for load balancers and three for databases. The first two of each must never change: they are in use."
  }
  assert {
    condition     = length(output.for_cluster.ready_certificates) == 22 && join(" ", output.for_cluster.also_hosts["extend"]) == "api.extend.teamofsilicons.com"
    error_message = "Part 2 gets the certificates that AWS has issued: one per app, also with an older name."
  }
  assert {
    condition     = join(" ", output.for_cluster.valkey_apps) == "extend"
    error_message = "Valkey only for apps that ask for it."
  }
  assert {
    condition     = join(" ", sort([for n in aws_budgets_budget.month.notification : "${n.notification_type}:${n.threshold}:${n.threshold_type}"])) == "ACTUAL:350:ABSOLUTE_VALUE ACTUAL:500:ABSOLUTE_VALUE FORECASTED:500:ABSOLUTE_VALUE" && one(aws_budgets_budget.month.cost_filter[*].name) == "Region"
    error_message = "Mails at 350 and 500 dollars in our region, and when AWS expects more than 500."
  }
  assert {
    condition     = output.for_cluster.quic_names["stream"] == "quic.stream.teamofsilicons.com"
    error_message = "Stream's extra name comes from needs.yaml."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.watch.policy).Statement[0].Action == ["cloudwatch:ListMetrics", "cloudwatch:GetMetricData"]
    error_message = "The watching job may only read numbers."
  }
  assert {
    condition     = length(output.image_stores) == 23 && length(output.github_roles.build) == 22
    error_message = "One image store per app, one more for Calc's own worker image, and one build role per app."
  }
}

run "certificate_for_the_page_we_will_be_back_soon" {
  command   = apply
  state_key = "page-certificate"
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    page_certificate = true
    old_names        = ["api.old.teamofsilicons.com"]
  }
  assert {
    condition     = length(output.for_cluster.ready_certificates) == 24 && length(setsubtract(["*.teamofsilicons.com", "api.old.teamofsilicons.com"], keys(output.for_cluster.ready_certificates))) == 0 && length(output.dns_records) == 24
    error_message = "Two certificates more, for every name right below our domain and for an old name, each with its DNS record. The others stay."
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

# The real files of our apps, with AWS made up.
run "real_apps" {
  command   = apply
  state_key = "real"
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    apps_dir        = "../../apps"
    bucket_prefix   = "abcdefghij0123456789" # the longest one allowed
    github_subjects = {}
    aws_resources   = {} # Browser's and Briefcase's functions don't exist yet
  }
  assert {
    condition     = length(output.for_cluster.roles) >= 22 && length(output.for_cluster.roles) == length(output.for_cluster.practice_roles)
    error_message = "Every app gets its two roles."
  }
  assert {
    condition     = !contains(keys(output.for_cluster.roles), "sample")
    error_message = "The sample app gets nothing in production."
  }
  # S3 rounds up to the next midnight twice: when the file goes, and when its old version goes.
  assert {
    condition     = alltrue([for e in ["production", "practice"] : var.delete_after_days["browser"]["recordings"]["recordings/archive/"] + (e == "practice" ? 1 : var.old_versions_days_of["browser"]) + 2 <= 180])
    error_message = "Browser promises that a recording is really gone after 180 days."
  }
  assert {
    condition     = contains(keys(output.image_stores), "silicon/present-converter")
    error_message = "Present's converter has an image store of its own."
  }
  assert {
    condition     = alltrue([for names in concat(values(output.buckets), values(output.practice_buckets)) : alltrue([for n in values(names) : length(n) <= 63])])
    error_message = "AWS takes at most 63 letters for a bucket."
  }
  assert {
    condition     = length(distinct(flatten([for names in concat(values(output.buckets), values(output.practice_buckets)) : values(names)]))) == length(flatten([for names in concat(values(output.buckets), values(output.practice_buckets)) : values(names)]))
    error_message = "No two buckets with the same name."
  }
  assert {
    condition     = join(", ", sort(output.missing_rights)) == "briefcase has no lambda:InvokeFunction, browser has no lambda:InvokeFunction"
    error_message = "Only these two wait for something."
  }
  assert {
    condition     = contains(keys(output.buckets), "browser") && contains(keys(output.buckets), "briefcase") && contains(keys(output.image_stores), "silicon/briefcase")
    error_message = "Buckets and image stores don't wait for a missing right."
  }
  expect_failures = [check.every_app_can_be_built, check.every_right_has_a_target]
}

run "right_without_a_target_is_left_out_with_a_warning" {
  command   = apply
  state_key = "missing"
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    aws_resources = {}
  }
  expect_failures = [check.every_right_has_a_target]
  assert {
    condition     = join(", ", output.missing_rights) == "ring has no lambda:InvokeFunction"
    error_message = "The output says plainly what is missing."
  }
  assert {
    condition     = contains(keys(output.for_cluster.roles), "ring")
    error_message = "The app gets its role all the same."
  }
}

run "target_for_a_right_nobody_asks_for_is_refused" {
  command = plan
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    aws_resources = { ring = { "lambda:invokefunction" = ["arn:aws:lambda:ap-south-1:000000000000:function:example"] } }
  }
  expect_failures = [output.for_cluster, check.every_right_has_a_target]
}

run "older_name_of_another_domain_is_refused" {
  command   = plan
  state_key = "other-domain"
  module {
    source = "../../terraform/production/1-base"
  }
  variables {
    apps_dir        = "./broken/other-domain"
    aws_resources   = {}
    github_subjects = { hook = "repo:example/silicon-hook:ref:refs/heads/main" }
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
