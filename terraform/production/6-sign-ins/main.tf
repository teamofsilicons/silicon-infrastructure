# Off: nobody has run this folder. Where 12 of our websites, and the one for developers, remember who is signed in (DynamoDB).
# They run at Vercel, which keeps no files, and without such a table their code refuses every sign-in.
#
# Per website: one small table, and one role that only the live version of that website may use. No password anywhere: Vercel
# gives each website a proof that is valid for a short time, and AWS checks it. Previews of a website don't get in.
# The tables start empty, so everybody signs in once more. The website encrypts each row before it writes it.
#
# Without `websites` it makes nothing. Afterwards put the output `vercel_settings` into the settings of each project at Vercel,
# and only then build the websites: they keep the settings they were built with.
# Price: cents a month, and nothing for a table that nobody uses.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/6-sign-ins.tfstate"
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

variable "websites" {
  description = "App => the account (team) and the project at Vercel, both exactly as they stand in the addresses there"
  type        = map(object({ team = string, project = string }))
  default     = {}
  validation {
    condition = length(setsubtract(keys(var.websites), [
      "briefcase", "calc", "commit", "connect", "developers", "dm", "extend", "hook", "organizations", "present", "remind", "waveform", "write",
    ])) == 0
    error_message = "Only these 13 websites need a table. The others keep nothing."
  }
  validation {
    condition     = alltrue([for w in values(var.websites) : can(regex("^[a-z0-9][a-z0-9._-]*$", w.team)) && can(regex("^[a-z0-9][a-z0-9._-]*$", w.project))])
    error_message = "Team and project as in the address at Vercel: small letters, digits, dots and dashes. A star would let others in."
  }
  validation {
    condition     = length(distinct([for w in values(var.websites) : "${w.team}/${w.project}"])) == length(var.websites)
    error_message = "Two websites have the same project, so one of them could read the sign-ins of the other."
  }
}

variable "known_teams" {
  description = "Teams that this AWS account trusts already (IAM, Identity providers, oidc.vercel.com/TEAM). AWS allows each one only once"
  type        = set(string)
  default     = []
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
  base  = data.terraform_remote_state.base.outputs.for_cluster
  names = { for app in keys(var.websites) : app => "${local.base.name}-${app}-sign-ins" }
  teams = toset([for w in values(var.websites) : w.team])
  trusted = merge(
    { for team, p in aws_iam_openid_connect_provider.vercel : team => p.arn },
    { for team, p in data.aws_iam_openid_connect_provider.vercel : team => p.arn },
  )
}

# ---- whom AWS believes ----

resource "aws_iam_openid_connect_provider" "vercel" {
  for_each       = setsubtract(local.teams, var.known_teams)
  url            = "https://oidc.vercel.com/${each.key}"
  client_id_list = ["https://vercel.com/${each.key}"]
}

data "aws_iam_openid_connect_provider" "vercel" {
  for_each = setintersection(local.teams, var.known_teams)
  url      = "https://oidc.vercel.com/${each.key}"
}

# ---- the tables ----

# The same form as the websites' code: one key `pk`, and `expires` in seconds, after which AWS deletes the row.
resource "aws_dynamodb_table" "sign_ins" {
  for_each                    = var.websites
  name                        = local.names[each.key]
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  deletion_protection_enabled = true # losing a table signs everybody out of that website. To remove one, set this to false first

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires"
    enabled        = true
  }
}

# ---- one role per website ----

resource "aws_iam_role" "website" {
  for_each    = var.websites
  name        = local.names[each.key]
  description = "The live website of ${each.key} at Vercel. Only its own table with sign-ins"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.trusted[each.value.team] }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "oidc.vercel.com/${each.value.team}:aud" = "https://vercel.com/${each.value.team}"
          "oidc.vercel.com/${each.value.team}:sub" = "owner:${each.value.team}:project:${each.value.project}:environment:production"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "website" {
  for_each = var.websites
  name     = "own-table"
  role     = aws_iam_role.website[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:GetItem", "dynamodb:PutItem"]
      Resource = [aws_dynamodb_table.sign_ins[each.key].arn]
    }]
  })
}

output "vercel_settings" {
  description = "For each project at Vercel, only for the environment Production. No passwords, but our account number is in it"
  value = { for app in keys(var.websites) : app => {
    REFRESH_STATE_TABLE    = aws_dynamodb_table.sign_ins[app].name
    REFRESH_STATE_REGION   = local.base.region
    REFRESH_STATE_ROLE_ARN = aws_iam_role.website[app].arn
  } }
}
