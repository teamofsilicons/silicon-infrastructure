# The stores for our images (ECR), one per program. Staging and production use the same image.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "repositories" {
  type = set(string)
}

variable "keep_unused_days" {
  description = "An image that no server fetched for this long is removed"
  type        = number
  validation {
    condition     = var.keep_unused_days >= 60
    error_message = "At least 60. A server lives 21 days at most, so an image in use is fetched again long before that."
  }
}

resource "aws_ecr_repository" "this" {
  for_each             = var.repositories
  name                 = each.key
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false
  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Why this never removes a deployed image: AWS replaces every server after at most 21 days, and a new server has to
# fetch each image it runs. So whatever is deployed was fetched in the last weeks. Only what nobody fetched for
# keep_unused_days goes. Counting images instead ("keep the last 50") could hit an app that is rarely deployed.
resource "aws_ecr_lifecycle_policy" "this" {
  for_each   = var.repositories
  repository = aws_ecr_repository.this[each.key].name
  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Leftovers without a name"
        selection    = { tagStatus = "untagged", countType = "sinceImagePulled", countUnit = "days", countNumber = 60 }
        action       = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Not fetched by any server for a long time"
        selection    = { tagStatus = "any", countType = "sinceImagePulled", countUnit = "days", countNumber = var.keep_unused_days }
        action       = { type = "expire" }
      },
    ]
  })
}

output "arns" {
  value = { for name, r in aws_ecr_repository.this : name => r.arn }
}

output "urls" {
  value = { for name, r in aws_ecr_repository.this : name => r.repository_url }
}
