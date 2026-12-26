# Lets GitHub sign in to AWS without a stored key. GitHub proves which repo and branch a run belongs to,
# and AWS gives it a role for one hour.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "create_provider" {
  description = "false when this AWS account already trusts GitHub. An account can have this entry only once"
  type        = bool
}

variable "build_subjects" {
  description = "App => the exact sign-in subject of its repo's main branch"
  type        = map(string)
}

variable "infrastructure_subject" {
  description = "The exact subject of the infrastructure repo's main branch. Null: no role for it yet"
  type        = string
}

variable "build_workflows" {
  description = "Only these shared workflows get the build roles. Empty: every workflow on main of the app's repo"
  type        = list(string)
}

variable "repository_arns" {
  description = "App => its image stores"
  type        = map(list(string))
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  issuer       = "token.actions.githubusercontent.com"
  account      = data.aws_caller_identity.current.account_id
  partition    = data.aws_partition.current.partition
  provider_arn = "arn:${local.partition}:iam::${local.account}:oidc-provider/${local.issuer}"
  # Keys for GitHub. A person stores them, Terraform only gives the right to read them.
  #   release-app: a GitHub App that may only start workflows in the infrastructure repo
  #   record-key:  an SSH key that may only write to that repo
  stored      = "arn:${local.partition}:ssm:${data.aws_region.current.region}:${local.account}:parameter/silicon/github"
  release_app = "${local.stored}/release-app"
  record_key  = "${local.stored}/record-key"
  any_image   = "arn:${local.partition}:ecr:${data.aws_region.current.region}:${local.account}:repository/silicon/*"
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_provider ? 1 : 0
  url            = "https://${local.issuer}"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "build" {
  for_each             = var.build_subjects
  name                 = "silicon-build-${each.key}"
  description          = "GitHub builds ${each.key} from main and stores the image"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = merge(
          {
            "${local.issuer}:aud" = "sts.amazonaws.com"
            "${local.issuer}:sub" = each.value
          },
          length(var.build_workflows) == 0 ? {} : { "${local.issuer}:job_workflow_ref" = var.build_workflows }
        )
      }
    }]
  })
  depends_on = [aws_iam_openid_connect_provider.github]
}

resource "aws_iam_role_policy" "build" {
  for_each = var.build_subjects
  name     = "build"
  role     = aws_iam_role.build[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SignInToTheImageStore"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = ["*"] # this right can't be limited. It gives no access by itself
      },
      {
        Sid    = "OwnImagesOnly"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload", "ecr:DescribeImages",
          "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = var.repository_arns[each.key]
      },
      {
        Sid      = "StartTheRelease"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = [local.release_app]
      },
    ]
  })
}

resource "aws_iam_role" "record_release" {
  count                = var.infrastructure_subject == null ? 0 : 1
  name                 = "silicon-record-release"
  description          = "The infrastructure repo checks that an image exists before it writes a release down"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.issuer}:aud" = "sts.amazonaws.com"
          "${local.issuer}:sub" = var.infrastructure_subject
        }
      }
    }]
  })
  depends_on = [aws_iam_openid_connect_provider.github]
}

resource "aws_iam_role_policy" "record_release" {
  count = var.infrastructure_subject == null ? 0 : 1
  name  = "record"
  role  = aws_iam_role.record_release[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "SeeImages", Effect = "Allow", Action = ["ecr:DescribeImages"], Resource = [local.any_image] },
      { Sid = "WriteTheReleaseDown", Effect = "Allow", Action = ["ssm:GetParameter"], Resource = [local.record_key] },
    ]
  })
}

output "build_role_arns" {
  value = { for app, r in aws_iam_role.build : app => r.arn }
}

output "record_release_role_arn" {
  value = one(aws_iam_role.record_release[*].arn)
}
