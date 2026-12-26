# The stores for our images (ECR), one per program. Staging and production use the same image.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "repositories" {
  type = set(string)
}

variable "keep" {
  description = "How many images of each program stay. Older ones are removed. Never by age: an app that is rarely released must not lose its image"
  type        = number
  validation {
    condition     = var.keep >= 10
    error_message = "At least 10, so that there is always a way back."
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
        # Parts of an image have no tag of their own. AWS never removes one while its image is there, so this only catches leftovers.
        rulePriority = 1
        description  = "Leftover parts of removed images"
        selection    = { tagStatus = "untagged", countType = "imageCountMoreThan", countNumber = var.keep * 5 }
        action       = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Keep the newest ${var.keep}"
        selection    = { tagStatus = "tagged", tagPatternList = ["*"], countType = "imageCountMoreThan", countNumber = var.keep }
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
