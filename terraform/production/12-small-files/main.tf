# The files of the older programs on the small server: pictures, sounds and documents that lay at another provider before.
#
# One private bucket, the same standard as the buckets of our apps. Only the small server's role gets in: it may list, read and write, and not delete.
# So a mistake in a program can't lose a file: what is overwritten stays as an older version for 30 days.
# How people reach the public ones of these files comes later, and not by opening this bucket.
#
# This folder only adds things. The role belongs to ../8-small-server and only gets one more text here. Price: about $2.20 a month for 87 GB.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/12-small-files.tfstate"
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

variable "role" {
  description = "The role of the small server, from ../8-small-server"
  type        = string
  default     = "silicon-production-small-server"
}

variable "old_versions_days" {
  description = "So long an overwritten file can still be brought back"
  type        = number
  default     = 30
}

provider "aws" {
  region              = "ap-south-1"
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

# ---- bucket ----

resource "aws_s3_bucket" "files" {
  bucket = var.bucket
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "files" {
  bucket = aws_s3_bucket.files.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "files" {
  bucket = aws_s3_bucket.files.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "files" {
  bucket = aws_s3_bucket.files.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "files" {
  bucket                  = aws_s3_bucket.files.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "files" {
  bucket = aws_s3_bucket.files.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyEncryptedConnections"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.files.arn, "${aws_s3_bucket.files.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.files]
}

resource "aws_s3_bucket_lifecycle_configuration" "files" {
  bucket = aws_s3_bucket.files.id
  rule {
    id     = "tidy-up"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 3
    }
    # Only versions that were replaced. Current files are never touched.
    noncurrent_version_expiration {
      noncurrent_days = var.old_versions_days
    }
  }
}

# ---- rights ----

data "aws_iam_role" "small" {
  name = var.role
}

# AbortMultipartUpload only throws away an upload that isn't finished, never a file.
resource "aws_iam_role_policy" "files" {
  name = "files"
  role = data.aws_iam_role.small.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.files.arn },
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], Resource = "${aws_s3_bucket.files.arn}/*" },
    ]
  })
}

output "bucket" {
  value = aws_s3_bucket.files.bucket
}
