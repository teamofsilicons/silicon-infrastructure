# Off by default: nobody needs this folder for the normal setup. Our backends then call each other through the public load
# balancer, and that traffic also stays inside AWS's network.
#
# It is for the practice before a move, and for the move itself until the public addresses have changed. Inside our network, and only there, the address of every backend then leads to the
# internal load balancer, so that practice copies only reach each other. Run it after internal_load_balancer = true in
# ../2-cluster, and when that load balancer exists. `terraform destroy` here switches it off again.
# While a name is on, no app can report anything to that app: our apps refuse private addresses, and try again later. So a name must go
# as soon as its app is open to people (`only`).
# Safer in a running move is `open`: the name stays, but leads to the public load balancer. AWS swaps a record in one go. A deleted one says "no such
# address" for a moment, and our servers would remember that for up to 15 minutes. When all names are in `open`, the internal load balancer isn't needed.
# Price: 50 cents for each name, about 11 dollars for 22, once per month that it exists. AWS takes nothing for a name that is
# deleted within 12 hours. The internal load balancer itself costs about a dollar a day.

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

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}

variable "only" {
  description = "The apps whose addresses lead inside. Null: all. In a move in waves, the apps that aren't open yet"
  type        = list(string)
  default     = null
  validation {
    condition     = var.only == null || length(setsubtract(coalesce(var.only, []), keys(local.cluster.hosts))) == 0
    error_message = "Every name must be one of our apps."
  }
}

variable "open" {
  description = "The apps that are open to people. Their names lead to the public load balancer, so other apps can report to them again"
  type        = list(string)
  default     = []
  validation {
    condition     = length(setsubtract(var.open, keys(local.hosts))) == 0
    error_message = "Every name must be one of the apps whose address is switched on here."
  }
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
  hosts   = { for app, host in local.cluster.hosts : app => host if var.only == null ? true : contains(var.only, app) }
}

# Not asked for any more when every name leads to the public one: then the internal load balancer can go.
data "aws_lb" "internal" {
  count = length(setsubtract(keys(local.hosts), var.open)) > 0 ? 1 : 0
  name  = local.cluster.load_balancer
}

data "aws_lb" "public" {
  count = length(var.open) > 0 ? 1 : 0
  name  = trimsuffix(local.cluster.load_balancer, "-internal")
}

# One small zone per backend, not one for the whole domain: that one would hide all our other names inside the network.
resource "aws_route53_zone" "backend" {
  for_each = local.hosts
  name     = each.value
  comment  = "Inside our network only: ${each.key} through the internal load balancer"
  vpc {
    vpc_id = local.cluster.vpc_id
  }
}

resource "aws_route53_record" "backend" {
  for_each = local.hosts
  zone_id  = aws_route53_zone.backend[each.key].zone_id
  name     = each.value
  type     = "A"
  alias {
    name                   = contains(var.open, each.key) ? data.aws_lb.public[0].dns_name : data.aws_lb.internal[0].dns_name
    zone_id                = contains(var.open, each.key) ? data.aws_lb.public[0].zone_id : data.aws_lb.internal[0].zone_id
    evaluate_target_health = false
  }
}

output "names" {
  value = local.hosts
}
