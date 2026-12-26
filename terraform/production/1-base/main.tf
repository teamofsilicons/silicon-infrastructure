# Part 1 of 2: everything that costs nothing or cents while nobody uses it.
# Network, image store, file buckets, one role per app, GitHub's sign-in, certificates, budget alarm.
# Part 2 (../2-cluster) reads what this part gives out at its end.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  # Bucket and region come from ../../state.tfvars, which is not in Git:
  #   terraform init -backend-config=../../state.tfvars
  backend "s3" {
    key          = "production/1-base.tfstate"
    encrypt      = true
    use_lockfile = true # two people can't change things at the same time
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

locals {
  name = "silicon-production"
  apps = module.needs.apps

  # The website of an app: backend.hook.example.com belongs to hook.example.com.
  websites = { for app, n in local.apps : app => ["https://${trimprefix(n.host, "backend.")}"] }

  # Rights that an app asks for, but nobody has said yet what for. The app gets everything else and works without them.
  # A right over files needs no target: it is always for the app's own buckets.
  missing_rights = flatten([for app, n in local.apps : [
    for right in n.aws : "${app} has no ${right}" if !startswith(right, "s3:") && length(try(var.aws_resources[app][right], [])) == 0
  ]])

  mistakes = concat(
    flatten([for app, rights in var.aws_resources : [
      for right in keys(rights) : "aws_resources names ${right} for ${app}, but its needs.yaml doesn't ask for that" if !contains(try(local.apps[app].aws, []), right)
    ]]),
    flatten([for app, buckets in var.existing_buckets : [
      for name in keys(buckets) : "existing_buckets names ${app}/${name}, which is not in its needs.yaml" if !contains(try(local.apps[app].files[*].name, []), name)
    ]]),
    flatten([for app, n in local.apps : [
      for h in concat([n.host], n.also_hosts) : "${app}: the host ${h} is not below ${var.domain}" if !endswith(h, ".${var.domain}")
    ]]),
  )
}

module "needs" {
  source   = "../../modules/needs"
  apps_dir = coalesce(var.apps_dir, "${path.module}/../../../apps")
  skip     = var.skip_apps
}

module "network" {
  source = "../../modules/network"
  name   = local.name
  cidr   = var.network_cidr
}

module "registry" {
  source       = "../../modules/registry"
  repositories = module.needs.repositories
  keep         = var.keep_images
}

# ---- apps ----

module "app" {
  source            = "../../modules/app"
  for_each          = local.apps
  app               = each.key
  environment       = "production"
  cluster_name      = local.name
  namespaces        = [each.key]
  service_account   = each.key
  files             = each.value.files
  bucket_prefix     = var.bucket_prefix
  existing_buckets  = try(var.existing_buckets[each.key], {})
  browser_origins   = try(var.browser_origins[each.key], local.websites[each.key])
  old_versions_days = lookup(var.old_versions_days_of, each.key, var.old_versions_days)
  delete_after_days = try(var.delete_after_days[each.key], {})
  aws_rights = {
    for right in each.value.aws : right => try(var.aws_resources[each.key][right], [])
    if startswith(right, "s3:") || length(try(var.aws_resources[each.key][right], [])) > 0
  }
  only_migrate = each.value.only_migrate
}

check "every_right_has_a_target" {
  assert {
    condition     = length(local.missing_rights) == 0
    error_message = "Still missing: ${join(", ", local.missing_rights)}. Everything else of these apps is made. Name the targets in aws_resources when they exist, and apply again."
  }
}

# For the practice copy of the data: own buckets and own secrets, never the real ones. Of the
# extra AWS rights it only gets those over its own practice files.
module "practice" {
  source            = "../../modules/app"
  for_each          = var.practice ? local.apps : {}
  app               = each.key
  environment       = "practice"
  cluster_name      = local.name
  namespaces        = [each.key, "${each.key}-practice"]
  service_account   = "${each.key}-practice"
  files             = each.value.files
  bucket_prefix     = var.bucket_prefix
  browser_origins   = try(var.browser_origins[each.key], local.websites[each.key])
  old_versions_days = 1
  delete_after_days = try(var.delete_after_days[each.key], {})
  aws_rights        = { for right in each.value.aws : right => [] if startswith(right, "s3:") }
  only_migrate      = each.value.only_migrate
}

# The job that watches a new release looks at the error count of the load balancer. One role for all apps, because it can
# only read numbers. AWS allows nothing narrower than "*" for these two rights.
resource "aws_iam_role" "watch" {
  name        = "${local.name}-watch"
  description = "The job that watches a new release"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = { "aws:RequestTag/eks-cluster-name" = local.name }
        StringLike   = { "aws:RequestTag/kubernetes-service-account" = "*-watch" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "watch" {
  name = "read-numbers"
  role = aws_iam_role.watch.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["cloudwatch:ListMetrics", "cloudwatch:GetMetricData"], Resource = ["*"] }]
  })
}

# ---- GitHub ----

module "github" {
  source                 = "../../modules/github"
  create_provider        = var.create_github_provider
  build_subjects         = { for app, subject in var.github_subjects : app => subject if contains(keys(local.apps), app) }
  infrastructure_subject = var.github_infrastructure_subject
  build_workflows        = var.github_build_workflows
  repository_arns = {
    for app, n in local.apps : app => [for name in concat(["silicon/${app}"], [for i in n.images : "silicon/${app}-${i}"]) : module.registry.arns[name]]
  }
}

check "every_app_can_be_built" {
  assert {
    condition     = length(setsubtract(keys(local.apps), keys(var.github_subjects))) == 0
    error_message = "No build role yet for: ${join(", ", setsubtract(keys(local.apps), keys(var.github_subjects)))}. Add their subject to github_subjects."
  }
}

# ---- addresses ----

module "certificates" {
  source = "../../modules/certificates"
  names  = merge({ for n in local.apps : n.host => n.also_hosts }, var.page_certificate ? { "*.${var.domain}" = [] } : {}, { for name in var.old_names : name => [] })
  wait   = var.wait_for_certificates
}

check "certificates_per_load_balancer" {
  assert {
    condition     = length(local.apps) + (var.page_certificate ? 1 : 0) + length(var.old_names) <= 26
    error_message = "A load balancer takes 1 + 25 certificates. Ask AWS for a higher number first (Service Quotas, L-9365A611). See terraform/README.md."
  }
}

# ---- money ----

# Everything in our region. Services without a region, such as Route 53, are not in it (cents).
resource "aws_budgets_budget" "month" {
  name         = "${local.name}-month"
  budget_type  = "COST"
  time_unit    = "MONTHLY"
  limit_amount = tostring(var.budget_limit_usd)
  limit_unit   = "USD"

  cost_filter {
    name   = "Region"
    values = [var.region]
  }

  # Without this, AWS counts what is left after credits. That is 0 today, so the alarm would never ring.
  cost_types {
    include_credit = false
    include_refund = false
  }

  dynamic "notification" {
    for_each = [
      { type = "ACTUAL", usd = var.budget_first_mail_usd },
      { type = "ACTUAL", usd = var.budget_limit_usd },
      { type = "FORECASTED", usd = var.budget_limit_usd },
    ]
    content {
      comparison_operator        = "GREATER_THAN"
      notification_type          = notification.value.type
      threshold                  = notification.value.usd
      threshold_type             = "ABSOLUTE_VALUE"
      subscriber_email_addresses = var.budget_emails
    }
  }
}
