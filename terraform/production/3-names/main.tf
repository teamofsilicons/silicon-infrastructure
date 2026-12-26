# Off by default: nobody needs this folder for the normal setup. Our backends then call each other through the public load
# balancer, and that traffic also stays inside AWS's network.
#
# It is for the practice before a move. Inside our network, and only there, the address of a backend that others call then
# leads to the internal load balancer. Run it after platform/ was given `internalLoadBalancer: true` and that load balancer
# exists. `terraform destroy` here switches it off again.
# Price: 50 cents a month per name. The internal load balancer itself costs about a dollar a day.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/3-names.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

variable "state_bucket" {
  description = "The bucket from ../../state.tfvars"
  type        = string
}

variable "state_region" {
  type    = string
  default = "ap-south-1"
}

variable "backends" {
  description = "Backends that others call, for example [\"accounts\", \"ting\"]. Left out: those that a needs.yaml lists under `calls`"
  type        = set(string)
  default     = null
}

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}

provider "aws" {
  region              = local.cluster.region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

data "terraform_remote_state" "cluster" {
  backend = "s3"
  config = {
    bucket = var.state_bucket
    region = var.state_region
    key    = "production/2-cluster.tfstate"
  }
}

locals {
  cluster = data.terraform_remote_state.cluster.outputs.for_names
  called  = var.backends == null ? toset(local.cluster.called) : var.backends
  names   = { for app in local.called : app => local.cluster.hosts[app] } # a wrong app name stops here
}

data "aws_lb" "internal" {
  name = local.cluster.load_balancer
}

# One small zone per backend, not one for the whole domain: that one would hide all our other names inside the network.
resource "aws_route53_zone" "backend" {
  for_each = local.names
  name     = each.value
  comment  = "Inside our network only: ${each.key} through the internal load balancer"
  vpc {
    vpc_id = local.cluster.vpc_id
  }
}

resource "aws_route53_record" "backend" {
  for_each = local.names
  zone_id  = aws_route53_zone.backend[each.key].zone_id
  name     = each.value
  type     = "A"
  alias {
    name                   = data.aws_lb.internal.dns_name
    zone_id                = data.aws_lb.internal.zone_id
    evaluate_target_health = false
  }
}

output "names" {
  value = local.names
}
