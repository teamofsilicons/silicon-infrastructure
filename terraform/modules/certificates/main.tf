# HTTPS certificates. One per address, so that a new app never touches the certificate of another one.
# DNS is at Namecheap, so this module only says which records a person has to add there.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "names" {
  description = "Host names, or one with a star such as *.staging.example.com"
  type        = set(string)
}

variable "wait" {
  description = "Wait until AWS has seen the DNS records. Only useful after somebody added them"
  type        = bool
}

resource "aws_acm_certificate" "this" {
  for_each          = var.names
  domain_name       = each.key
  validation_method = "DNS"
  tags              = { Name = each.key }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_acm_certificate_validation" "this" {
  for_each        = var.wait ? var.names : []
  certificate_arn = aws_acm_certificate.this[each.key].arn
  timeouts {
    create = "15m"
  }
}

output "arns" {
  value = { for name, c in aws_acm_certificate.this : name => c.arn }
}

output "ready" {
  description = "Only those that AWS has issued"
  value       = { for name, c in aws_acm_certificate.this : name => c.arn if c.status == "ISSUED" }
}

output "records" {
  description = "DNS records that prove to AWS that the names are ours. They stay for ever: AWS uses them for each renewal"
  value = {
    for name, c in aws_acm_certificate.this : name => {
      type  = one(c.domain_validation_options[*].resource_record_type)
      name  = trimsuffix(one(c.domain_validation_options[*].resource_record_name), ".")
      value = trimsuffix(one(c.domain_validation_options[*].resource_record_value), ".")
    }
  }
}
