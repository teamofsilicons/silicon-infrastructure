# Off: nobody has run this folder. Two small programs that AWS runs only when an app calls them (Lambda):
#   briefcase  makes previews, reads the text of PDFs and office files, and makes light copies of sound
#   browser    makes the videos of browser sessions smaller and stores them
#
# Without `zips` it makes nothing. Each program is made as soon as its zip is named there, so the two can come one after the other.
# Until then Briefcase's files wait for their previews and Browser tries again later. Nothing is lost.
# Afterwards put the output `aws_resources` into ../1-base and apply that. Only then may the apps call them.
# Price: cents. AWS counts only the seconds in which they work.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/5-functions.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

variable "state_bucket" {
  description = "The bucket from ../../state.tfvars"
  type        = string
}

variable "state_region" {
  type    = string
  default = "ap-south-1"
}

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}

variable "zips" {
  description = "App => path of its finished zip on this computer. The app's own repo says how to make it"
  type        = map(string)
  default     = {}
  validation {
    condition     = length(setsubtract(keys(var.zips), ["briefcase", "browser"])) == 0
    error_message = "Only briefcase and browser have a function."
  }
}

provider "aws" {
  region              = local.base.region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

data "terraform_remote_state" "base" {
  backend = "s3"
  config = {
    bucket = var.state_bucket
    region = var.state_region
    key    = "production/1-base.tfstate"
  }
}

locals {
  base    = data.terraform_remote_state.base.outputs.for_cluster
  buckets = data.terraform_remote_state.base.outputs.buckets

  # The same numbers as today. The names also stand in apps/<app>/production/settings.yaml. A test compares them.
  all = {
    briefcase = {
      name     = "silicon-production-briefcase-render"
      runtime  = "python3.14"
      handler  = "handler.handler"
      memory   = 2048
      seconds  = 120
      disk     = 512
      log_days = 14
      writes   = [] # Briefcase hands it addresses that are valid for a short time
    }
    browser = {
      name     = "silicon-production-browser-recordings"
      runtime  = "python3.13"
      handler  = "handler.handle"
      memory   = 3008
      seconds  = 900
      disk     = 10240
      log_days = 30
      writes   = ["arn:aws:s3:::${try(local.buckets.browser.recordings, "missing")}/recordings/*"]
    }
  }
  functions = { for app, f in local.all : app => f if contains(keys(var.zips), app) }
}

# ---- the zips ----

resource "aws_s3_bucket" "zips" {
  count  = length(var.zips) > 0 ? 1 : 0
  bucket = "${local.base.bucket_prefix}-production-functions"
}

resource "aws_s3_bucket_public_access_block" "zips" {
  count                   = length(aws_s3_bucket.zips)
  bucket                  = aws_s3_bucket.zips[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_object" "zip" {
  for_each = local.functions
  bucket   = aws_s3_bucket.zips[0].id
  key      = "${each.key}/${filesha256(var.zips[each.key])}.zip" # new content, new name
  source   = var.zips[each.key]

  lifecycle {
    create_before_destroy = true
  }
  depends_on = [aws_s3_bucket_public_access_block.zips]
}

# ---- the programs ----

resource "aws_cloudwatch_log_group" "function" {
  for_each          = local.functions
  name              = "/silicon/production/functions/${each.key}"
  retention_in_days = each.value.log_days
}

# May write its own log, and Browser's also videos into Browser's bucket. Nothing else: no reading, no secrets, no other app.
resource "aws_iam_role" "function" {
  for_each    = local.functions
  name        = each.value.name
  description = "The function ${each.value.name}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "function" {
  for_each = local.functions
  name     = "own-log-and-files"
  role     = aws_iam_role.function[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{ Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = ["${aws_cloudwatch_log_group.function[each.key].arn}:*"] }],
      [for target in each.value.writes : { Effect = "Allow", Action = ["s3:PutObject"], Resource = [target] }],
    )
  })
}

resource "aws_lambda_function" "function" {
  for_each         = local.functions
  function_name    = each.value.name
  description      = "Called only by ${each.key}"
  role             = aws_iam_role.function[each.key].arn
  runtime          = each.value.runtime
  architectures    = ["arm64"]
  handler          = each.value.handler
  memory_size      = each.value.memory
  timeout          = each.value.seconds
  s3_bucket        = aws_s3_object.zip[each.key].bucket
  s3_key           = aws_s3_object.zip[each.key].key
  source_code_hash = filebase64sha256(var.zips[each.key])

  ephemeral_storage {
    size = each.value.disk
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.function[each.key].name
  }

  lifecycle {
    precondition {
      condition     = each.key != "browser" || can(local.buckets.browser.recordings)
      error_message = "Browser's bucket is not there yet. Run ../1-base first."
    }
  }
  depends_on = [aws_iam_role_policy.function]
}

output "aws_resources" {
  description = "Goes into aws_resources in the settings of ../1-base. It lets each app call its own function"
  value       = { for app, f in aws_lambda_function.function : app => { "lambda:InvokeFunction" = [f.arn] } }
}
