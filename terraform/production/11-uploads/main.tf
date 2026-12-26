# Where the website for developers puts large files for a moment, until Apps has them. A person's browser sends the file straight there.
#
# The website runs at Vercel and has no password for AWS: Vercel gives it a proof that is valid for a short time, and AWS checks it. Only the live version
# of this one project gets in, and it may only store, read and delete below `incoming/`. AWS deletes everything a day later, at the latest in the night after that.
#
# The sign-in of the Vercel team exists already and is only read here. If it ever disappears, this website and several others can't get in any more.
# Afterwards: the output `vercel_settings` into the project's settings at Vercel, then a new build. Price: cents a month.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/11-uploads.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

variable "account_id" {
  description = "Our AWS account number. Terraform refuses to run in any other account"
  type        = string
}

variable "bucket" {
  description = "A name that nobody in the world has yet, at most 63 characters"
  type        = string
}

variable "team" {
  description = "The account (team) at Vercel, as it stands in the address there"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9._-]*$", var.team))
    error_message = "Small letters, digits, dots and dashes. A star would let others in."
  }
}

variable "project" {
  description = "The project at Vercel, as it stands in the address there"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9._-]*$", var.project))
    error_message = "Small letters, digits, dots and dashes. A star would let others in."
  }
}

variable "website" {
  description = "The one website whose pages may send files there"
  type        = string
  validation {
    condition     = can(regex("^https://[a-z0-9.-]+$", var.website))
    error_message = "Like https://example.com, without a path."
  }
}

provider "aws" {
  region              = "ap-south-1"
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

locals {
  name   = "silicon-production-developers-uploads"
  issuer = "oidc.vercel.com/${var.team}"
}

# ---- bucket ----

resource "aws_s3_bucket" "uploads" {
  bucket = var.bucket
}

resource "aws_s3_bucket_server_side_encryption_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket                  = aws_s3_bucket.uploads.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyEncryptedConnections"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.uploads.arn, "${aws_s3_bucket.uploads.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.uploads]
}

resource "aws_s3_bucket_lifecycle_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    id     = "gone-after-a-day"
    status = "Enabled"
    filter {}
    expiration {
      days = 1
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  cors_rule {
    allowed_headers = ["content-type"]
    allowed_methods = ["PUT"]
    allowed_origins = [var.website]
    max_age_seconds = 3600
  }
}

# ---- role ----

data "aws_iam_openid_connect_provider" "vercel" {
  url = "https://${local.issuer}"
}

resource "aws_iam_role" "website" {
  name        = local.name
  description = "The website for developers, live version only: files on their way"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = data.aws_iam_openid_connect_provider.vercel.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = { StringEquals = {
        "${local.issuer}:aud" = "https://vercel.com/${var.team}"
        "${local.issuer}:sub" = "owner:${var.team}:project:${var.project}:environment:production"
      } }
    }]
  })
}

resource "aws_iam_role_policy" "website" {
  name = "files-on-their-way"
  role = aws_iam_role.website.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
      Resource = "${aws_s3_bucket.uploads.arn}/incoming/*"
    }]
  })
}

output "vercel_settings" {
  description = "Names and values for the project's settings at Vercel. Nothing in them is secret"
  value = {
    UPLOAD_BUCKET   = aws_s3_bucket.uploads.bucket
    UPLOAD_REGION   = "ap-south-1"
    UPLOAD_ROLE_ARN = aws_iam_role.website.arn
  }
}
