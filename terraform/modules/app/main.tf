# What one app gets on AWS: its role and its buckets. Nothing of any other app.
# Made twice per app: once for real (production), once for practice. The practice role never reaches real files or secrets.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "app" {
  type = string
}

variable "environment" {
  description = "production or practice"
  type        = string
}

variable "cluster_name" {
  type = string
}

variable "namespaces" {
  description = "Where the app's pods run in the cluster"
  type        = list(string)
}

variable "service_account" {
  description = "What the app's pods sign in as in the cluster"
  type        = string
}

variable "files" {
  description = "Buckets from needs.yaml"
  type        = list(object({ name = string, browser = bool }))
}

variable "bucket_prefix" {
  type = string
}

variable "existing_buckets" {
  description = "Buckets that are there already and stay where they are. The app gets access, and Terraform never changes them"
  type        = map(object({ bucket = string, kms_key_arn = optional(string) }))
  default     = {}
}

variable "browser_origins" {
  description = "Websites from which a browser may upload and download directly"
  type        = list(string)
}

variable "old_versions_days" {
  description = "How long a replaced or deleted file can be brought back"
  type        = number
}

variable "aws_rights" {
  description = "Exact AWS right => the things it is for. [\"*\"] only for rights that have no such thing. A right over files (s3:...) is always for the app's own buckets, whatever stands here"
  type        = map(list(string))
  default     = {}
}

variable "delete_after_days" {
  description = "Bucket name in needs.yaml => beginning of the file names => days after which those files are deleted. \"\" means all files"
  type        = map(map(number))
  default     = {}
}

variable "only_migrate" {
  description = "Names of secrets that only the migrate job may see, never the running server"
  type        = list(string)
  default     = []
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  partition     = data.aws_partition.current.partition
  new_buckets   = { for f in var.files : f.name => f if !contains(keys(var.existing_buckets), f.name) }
  given_buckets = { for f in var.files : f.name => var.existing_buckets[f.name] if contains(keys(var.existing_buckets), f.name) }
  bucket_names  = merge({ for k, f in local.new_buckets : k => "${var.bucket_prefix}-${var.environment}-${var.app}-${k}" }, { for k, b in local.given_buckets : k => b.bucket })
  bucket_arns   = [for k in sort(keys(local.bucket_names)) : "arn:${local.partition}:s3:::${local.bucket_names[k]}"]
  bucket_keys   = distinct(compact([for b in local.given_buckets : b.kms_key_arn]))
  secrets       = "arn:${local.partition}:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter/silicon/${var.environment}/${var.app}"

  statements = concat(
    [{
      Sid      = "ReadOwnSecrets"
      Effect   = "Allow"
      Action   = ["ssm:GetParameter", "ssm:GetParameters"]
      Resource = ["${local.secrets}/*"]
    }],
    length(var.only_migrate) == 0 ? [] : [{
      Sid      = "SecretsOfTheMigrateJob"
      Effect   = "Deny"
      Action   = ["ssm:GetParameter", "ssm:GetParameters"]
      Resource = [for name in var.only_migrate : "${local.secrets}/${name}"]
    }],
    length(local.bucket_arns) == 0 ? [] : [
      {
        Sid      = "SeeOwnBuckets"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
        Resource = local.bucket_arns
      },
      {
        # No right to delete old versions, so a mistake in an app can be undone. An app that must delete for good, such as
        # Briefcase, asks for that right in needs.yaml.
        Sid      = "UseOwnFiles"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
        Resource = [for arn in local.bucket_arns : "${arn}/*"]
      },
    ],
    length(local.bucket_keys) == 0 ? [] : [{
      Sid      = "UseKeysOfExistingBuckets"
      Effect   = "Allow"
      Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
      Resource = local.bucket_keys
    }],
    [for i, right in sort(keys(var.aws_rights)) : {
      Sid      = "Right${i}"
      Effect   = "Allow"
      Action   = [right]
      Resource = !startswith(right, "s3:") ? var.aws_rights[right] : [for arn in local.bucket_arns : strcontains(right, "Object") ? "${arn}/*" : arn]
    }],
  )
}

# ---- role ----

resource "aws_iam_role" "this" {
  name        = "silicon-${var.environment}-${var.app}"
  description = "Pods of ${var.app}, ${var.environment}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      # Only this app's own pods. The cluster itself decides which pods get a role at all (2-cluster).
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-name"           = var.cluster_name
          "aws:RequestTag/kubernetes-namespace"       = var.namespaces
          "aws:RequestTag/kubernetes-service-account" = var.service_account
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "this" {
  name   = "needs"
  role   = aws_iam_role.this.id
  policy = jsonencode({ Version = "2012-10-17", Statement = local.statements })
}

# ---- buckets ----

resource "aws_s3_bucket" "this" {
  for_each = local.new_buckets
  bucket   = local.bucket_names[each.key]

  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = length(local.bucket_names[each.key]) <= 63
      error_message = "The bucket name ${local.bucket_names[each.key]} is longer than 63 characters. Use a shorter bucket_prefix or name."
    }
  }
}

resource "aws_s3_bucket_versioning" "this" {
  for_each = local.new_buckets
  bucket   = aws_s3_bucket.this[each.key].id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = local.new_buckets
  bucket   = aws_s3_bucket.this[each.key].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each                = local.new_buckets
  bucket                  = aws_s3_bucket.this[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "this" {
  for_each = local.new_buckets
  bucket   = aws_s3_bucket.this[each.key].id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_policy" "tls_only" {
  for_each = local.new_buckets
  bucket   = aws_s3_bucket.this[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyEncryptedConnections"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = ["arn:${local.partition}:s3:::${local.bucket_names[each.key]}", "arn:${local.partition}:s3:::${local.bucket_names[each.key]}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.this]
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  for_each = local.new_buckets
  bucket   = aws_s3_bucket.this[each.key].id

  rule {
    id     = "tidy-up"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = min(7, var.old_versions_days)
    }
    # Only versions that were replaced or deleted. Current files are never touched.
    noncurrent_version_expiration {
      noncurrent_days = var.old_versions_days
    }
    # The mark that S3 leaves behind for a deleted file, once nothing is left under it.
    expiration {
      expired_object_delete_marker = true
    }
  }

  dynamic "rule" {
    for_each = lookup(var.delete_after_days, each.key, {})
    content {
      id     = "delete-${rule.key == "" ? "all" : trimsuffix(replace(rule.key, "/", "-"), "-")}"
      status = "Enabled"
      filter {
        prefix = rule.key == "" ? null : rule.key
      }
      expiration {
        days = rule.value
      }
    }
  }
  depends_on = [aws_s3_bucket_versioning.this]
}

resource "aws_s3_bucket_cors_configuration" "this" {
  for_each = { for k, f in local.new_buckets : k => f if f.browser }
  bucket   = aws_s3_bucket.this[each.key].id
  cors_rule {
    allowed_origins = var.browser_origins
    allowed_methods = ["GET", "HEAD", "PUT"] # with signed links; no page of ours sends a form (POST) to a bucket
    allowed_headers = ["*"]
    expose_headers  = ["ETag", "Content-Disposition", "Content-Length", "Content-Range"]
    max_age_seconds = 3600
  }
}

output "role_arn" {
  value = aws_iam_role.this.arn
}

output "buckets" {
  description = "Name in needs.yaml => real bucket"
  value       = local.bucket_names
}

output "existing_buckets" {
  value = { for k, b in local.given_buckets : k => b.bucket }
}
