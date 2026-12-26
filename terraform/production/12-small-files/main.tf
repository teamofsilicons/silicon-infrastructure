# The files of the older programs on the small server: pictures, sounds and documents that lay at another provider before.
#
# One private bucket, the same standard as the buckets of our apps. Only the small server's role gets in: it may list, read and write, and not delete.
# So a mistake in a program can't lose a file: what is overwritten stays as an older version for 30 days.
# With `address` and `open`, people reach these files through CloudFront, Amazon's network for handing out files. The bucket itself stays closed.
# So everything in this bucket is public as soon as `open` is true. A file that not everybody may see doesn't belong here.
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

variable "address" {
  description = "The name under which people get the files. Empty: no certificate, no address"
  type        = string
  default     = ""
  validation {
    condition     = var.address == "" || can(regex("^[a-z0-9-]+([.][a-z0-9-]+)+$", var.address))
    error_message = "Only the name, like files.example.com."
  }
}

variable "open" {
  description = "Hands out the files under the address. Only after nothing is left in the bucket that not everybody may see, and after the certificate's DNS entry is made"
  type        = bool
  default     = false
  validation {
    condition     = !var.open || var.address != ""
    error_message = "Without an address there is nothing to open."
  }
}

provider "aws" {
  region              = "ap-south-1"
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

# CloudFront takes certificates only from Virginia. No file lies there.
provider "aws" {
  alias               = "virginia"
  region              = "us-east-1"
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
    Statement = concat([{
      Sid       = "OnlyEncryptedConnections"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.files.arn, "${aws_s3_bucket.files.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }], [for d in aws_cloudfront_distribution.address : {
      Sid       = "OurAddressReads"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.files.arn}/*"
      Condition = { StringEquals = { "AWS:SourceArn" = d.arn } }
    }])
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

# ---- address ----

# Step 1: the certificate. Somebody has to make the DNS entry from the output `certificate_entry` once. It renews itself as long as the entry stays.
resource "aws_acm_certificate" "address" {
  count             = var.address == "" ? 0 : 1
  provider          = aws.virginia
  domain_name       = var.address
  validation_method = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

# Step 2, with `open = true`. Waits until Amazon has seen the DNS entry.
resource "aws_acm_certificate_validation" "address" {
  count           = var.open ? 1 : 0
  provider        = aws.virginia
  certificate_arn = aws_acm_certificate.address[0].arn
  timeouts {
    create = "10m"
  }
}

resource "aws_cloudfront_origin_access_control" "address" {
  count                             = var.open ? 1 : 0
  name                              = var.bucket
  description                       = "CloudFront signs each request, so the bucket knows who asks"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# Each file is kept for an hour, unless it says something else itself.
resource "aws_cloudfront_cache_policy" "address" {
  count       = var.open ? 1 : 0
  name        = var.bucket
  min_ttl     = 0
  default_ttl = 3600
  max_ttl     = 31536000
  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_gzip   = true
    enable_accept_encoding_brotli = true
    cookies_config {
      cookie_behavior = "none"
    }
    headers_config {
      header_behavior = "none"
    }
    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

# Any website may show the files, as before at the other provider. CloudFront keeps a copy of each file, so a file that has to go at once needs an
# invalidation as well, not only its deletion from the bucket.
resource "aws_cloudfront_response_headers_policy" "address" {
  count = var.open ? 1 : 0
  name  = var.bucket
  cors_config {
    access_control_allow_credentials = false
    access_control_max_age_sec       = 86400
    origin_override                  = true
    access_control_allow_headers {
      items = ["*"]
    }
    access_control_allow_methods {
      items = ["GET", "HEAD"]
    }
    access_control_allow_origins {
      items = ["*"]
    }
  }
  custom_headers_config {
    items {
      header   = "Cache-Control"
      value    = "max-age=3600"
      override = false
    }
  }
}

# Before some calls a browser asks first whether it may (OPTIONS). Only the bucket can answer that, and it needs this rule and the browser's question for it.
resource "aws_s3_bucket_cors_configuration" "files" {
  count  = var.open ? 1 : 0
  bucket = aws_s3_bucket.files.id
  cors_rule {
    allowed_headers = ["*"]
    allowed_methods = ["GET", "HEAD"]
    allowed_origins = ["*"]
    max_age_seconds = 86400
  }
}

data "aws_cloudfront_origin_request_policy" "browsers_question" {
  count = var.open ? 1 : 0
  name  = "Managed-CORS-S3Origin"
}

resource "aws_cloudfront_distribution" "address" {
  count           = var.open ? 1 : 0
  comment         = var.bucket
  enabled         = true
  is_ipv6_enabled = true
  http_version    = "http2and3"
  aliases         = [var.address]
  price_class     = "PriceClass_200" # with India
  origin {
    origin_id                = "files"
    domain_name              = aws_s3_bucket.files.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.address[0].id
  }
  default_cache_behavior {
    target_origin_id           = "files"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    viewer_protocol_policy     = "redirect-to-https"
    compress                   = true
    cache_policy_id            = aws_cloudfront_cache_policy.address[0].id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.browsers_question[0].id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.address[0].id
  }
  # A file that isn't there answers 403, because the address may not list the bucket. Remembered only for a moment, so a new file shows up at once.
  custom_error_response {
    error_code            = 403
    error_caching_min_ttl = 10
  }
  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.address[0].certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }
}

output "certificate_entry" {
  description = "The DNS entry for the certificate. It must stay for good"
  value       = [for c in aws_acm_certificate.address : [for o in c.domain_validation_options : { name = o.resource_record_name, type = o.resource_record_type, value = o.resource_record_value }]]
}

output "points_to" {
  description = "Where the address has to lead in DNS, at the very end"
  value       = [for d in aws_cloudfront_distribution.address : d.domain_name]
}

output "bucket" {
  value = aws_s3_bucket.files.bucket
}
