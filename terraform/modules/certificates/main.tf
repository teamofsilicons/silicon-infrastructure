# HTTPS certificates. One per app, with its older names on the same one, so that a new app never touches the certificate of another one.
# DNS is at Namecheap, so this module only says which records a person has to add there.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "names" {
  description = "Host name (or one with a star such as *.staging.example.com) => more names on the same certificate, at most 9"
  type        = map(list(string))
}

variable "wait" {
  description = "Wait until AWS has seen the DNS records. Only useful after somebody added them"
  type        = bool
}

resource "aws_acm_certificate" "this" {
  for_each                  = var.names
  domain_name               = each.key
  subject_alternative_names = length(each.value) > 0 ? each.value : null
  validation_method         = "DNS"
  tags                      = { Name = replace(each.key, "*", "any") } # AWS allows no star in a tag

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_acm_certificate_validation" "this" {
  for_each        = var.wait ? var.names : {}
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
  description = "DNS records that prove to AWS that the names are ours, one for each name. They stay for ever: AWS uses them for each renewal"
  value = flatten([
    for c in aws_acm_certificate.this : [
      for proof in c.domain_validation_options : {
        for_name = proof.domain_name
        type     = proof.resource_record_type
        name     = trimsuffix(proof.resource_record_name, ".")
        value    = trimsuffix(proof.resource_record_value, ".")
      }
    ]
  ])
}
