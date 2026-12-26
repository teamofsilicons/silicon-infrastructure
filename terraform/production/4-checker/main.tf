# Off: nobody has run this folder. A private connection from our network to the one in the other region where Apps' package checker runs.
# Without it everything in Apps works, except uploading Linux packages.
#
# The checker keeps its server and its private address. Nothing gets a public port, and AWS encrypts what goes between two regions.
# This folder makes the connection and the way there. The way back changes things that exist already, so a person does it by hand:
# `terraform output by_hand` says what. `terraform destroy` here takes the connection away again.
# Price: nothing for the connection, about 9 cents for each GB.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/4-checker.tfstate"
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

variable "other_region" {
  description = "Where the checker runs"
  type        = string
}

variable "other_vpc_id" {
  description = "The network that the checker's server is in"
  type        = string
}

variable "other_cidr" {
  description = "The addresses of that network"
  type        = string
  validation {
    condition     = can(cidrhost(var.other_cidr, 0))
    error_message = "Write it like 192.0.2.0/24."
  }
}

provider "aws" {
  region              = local.base.region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

provider "aws" {
  alias               = "other"
  region              = var.other_region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

data "terraform_remote_state" "base" {
  backend = "s3"
  config = {
    bucket = var.state_bucket
    region = var.state_region
    key    = "production/1-base.tfstate"
  }
}

locals {
  base = data.terraform_remote_state.base.outputs.for_cluster
}

# All our servers share one table of ways (modules/network).
data "aws_route_table" "servers" {
  subnet_id = local.base.server_subnet_ids[0]
}

resource "aws_vpc_peering_connection" "checker" {
  vpc_id      = local.base.vpc_id
  peer_vpc_id = var.other_vpc_id
  peer_region = var.other_region
  tags        = { Name = "${local.base.name}-package-checker" }

  lifecycle {
    precondition {
      condition     = split(".", var.other_cidr)[0] != split(".", local.base.network_cidr)[0]
      error_message = "The two networks start with the same number, so their addresses could overlap."
    }
  }
}

resource "aws_vpc_peering_connection_accepter" "checker" {
  provider                  = aws.other
  vpc_peering_connection_id = aws_vpc_peering_connection.checker.id
  auto_accept               = true
  tags                      = { Name = "${local.base.name}-package-checker" }
}

resource "aws_route" "there" {
  route_table_id            = data.aws_route_table.servers.id
  destination_cidr_block    = var.other_cidr
  vpc_peering_connection_id = aws_vpc_peering_connection_accepter.checker.id
}

output "by_hand" {
  description = "What is left in the other region. Each of the two can be taken away again"
  value = [
    "Route table of the checker's subnet: ${local.base.network_cidr} leads to ${aws_vpc_peering_connection.checker.id}",
    "Firewall of the checker's server: port 4312/tcp from ${local.base.network_cidr}",
    "../2-cluster: package_checker_address = the checker's private address. Then run argocd/install/setup.sh again",
  ]
}
