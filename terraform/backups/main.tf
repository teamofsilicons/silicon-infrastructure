# A private bucket for copies that only a few people may read. Nothing in it is ever deleted by itself.
# Used twice, each with its own settings and its own state (`-backend-config="key=..."`):
# - "before-pods": the backups made before the move to pods. Two weeks after everything is live, a person decides.
# - "kept-for-good": what we never delete.

terraform {
  required_version = ">= 1.11, < 2.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }
  # terraform init -backend-config=../state.tfvars
  backend "s3" {
    key          = "backups/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

variable "bucket" {
  type = string
}

variable "region" {
  type    = string
  default = "us-east-1" # where most of the old servers are. One bucket for all regions
}

variable "purpose" {
  description = "Label of the bucket: before-pods for the backups of the move, kept-for-good for what is never deleted"
  type        = string
  default     = "before-pods"
  validation {
    condition     = contains(["before-pods", "kept-for-good"], var.purpose)
    error_message = "before-pods or kept-for-good."
  }
}

variable "account_id" {
  description = "Our AWS account number. Terraform refuses to run in any other account"
  type        = string
}

variable "writers" {
  description = "Folder => ARN of the role of the old server that may put its own copies there. It can't read, list or delete anything"
  type        = map(string)
  default     = {}
}

variable "readers" {
  description = "ARNs of the people and roles that may read the backups. Everybody else is refused, also with wide S3 rights"
  type        = set(string)
  validation {
    condition     = length(var.readers) > 0
    error_message = "Without a reader nobody could restore anything."
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { "project" = "silicon-pods", "purpose" = var.purpose, "managed-by" = "terraform" }
  }
}

resource "aws_s3_bucket" "backups" {
  bucket = var.bucket
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "backups" {
  bucket = aws_s3_bucket.backups.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "backups" {
  bucket = aws_s3_bucket.backups.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "backups" {
  bucket = aws_s3_bucket.backups.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "backups" {
  bucket                  = aws_s3_bucket.backups.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# The rights are written here and not on the servers' roles, so nothing that exists has to change.
resource "aws_s3_bucket_policy" "backups" {
  bucket = aws_s3_bucket.backups.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Sid       = "OnlyEncryptedConnections"
          Effect    = "Deny"
          Principal = "*"
          Action    = "s3:*"
          Resource  = [aws_s3_bucket.backups.arn, "${aws_s3_bucket.backups.arn}/*"]
          Condition = { Bool = { "aws:SecureTransport" = "false" } }
        },
        {
          Sid       = "OnlyReadersRead"
          Effect    = "Deny"
          Principal = "*"
          Action    = ["s3:GetObject", "s3:GetObjectVersion"]
          Resource  = ["${aws_s3_bucket.backups.arn}/*"]
          Condition = { ArnNotLike = { "aws:PrincipalArn" = sort(var.readers) } }
        },
      ],
      [
        for folder, role in var.writers : {
          Sid       = "Put${replace(title(replace(folder, "-", " ")), " ", "")}"
          Effect    = "Allow"
          Principal = { AWS = role }
          Action    = ["s3:PutObject", "s3:AbortMultipartUpload"]
          Resource  = ["${aws_s3_bucket.backups.arn}/${folder}/*"]
        }
      ],
    )
  })
  depends_on = [aws_s3_bucket_public_access_block.backups]
}

output "bucket" {
  value = aws_s3_bucket.backups.bucket
}
