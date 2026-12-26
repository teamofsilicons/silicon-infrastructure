# The network of one environment, over three zones (separate buildings), because AWS sometimes has no server of a type left in one of them. Three kinds of subnets:
#   door:    only load balancers. The internet reaches these
#   servers: the servers with their pods. They have public addresses, so they can call out without a NAT gateway
#            (about 33 dollars a month each). Coming in is closed: no rule here or in the cluster lets the internet in
#   data:    Postgres and Valkey. No way to or from the internet
# All of this costs nothing while it is empty.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "name" {
  type = string
}

variable "cidr" {
  description = "Addresses of the network, a /16. Two networks of ours must not overlap"
  type        = string
  validation {
    condition     = can(cidrhost(var.cidr, 0)) && endswith(var.cidr, "/16")
    error_message = "Use a /16, for example 10.30.0.0/16."
  }
}

data "aws_region" "current" {}

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  # Only add at the end. A changed number moves a network, and Terraform would replace everything in it.
  zones = { a = 0, b = 1, c = 2 }
}

resource "aws_vpc" "this" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

# The rule set that everything gets when nobody names one. Empty: nothing in, nothing out.
resource "aws_default_security_group" "closed" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-closed" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = var.name }
}

resource "aws_subnet" "door" {
  for_each                = local.zones
  vpc_id                  = aws_vpc.this.id
  availability_zone       = data.aws_availability_zones.available.names[each.value]
  cidr_block              = cidrsubnet(var.cidr, 10, each.value) # /26, 59 addresses. A load balancer wants at least 8 free
  map_public_ip_on_launch = false
  tags = {
    Name                     = "${var.name}-door-${each.key}"
    "silicon/subnet"         = "door"
    "kubernetes.io/role/elb" = "1" # EKS puts public load balancers here, and only here
  }
}

resource "aws_subnet" "servers" {
  for_each                = local.zones
  vpc_id                  = aws_vpc.this.id
  availability_zone       = data.aws_availability_zones.available.names[each.value]
  cidr_block              = cidrsubnet(var.cidr, 3, each.value + 1) # /19, about 8000 addresses. Every pod uses one
  map_public_ip_on_launch = true
  tags = {
    Name             = "${var.name}-servers-${each.key}"
    "silicon/subnet" = "servers"
  }
}

resource "aws_subnet" "data" {
  for_each          = local.zones
  vpc_id            = aws_vpc.this.id
  availability_zone = data.aws_availability_zones.available.names[each.value]
  cidr_block        = cidrsubnet(var.cidr, 8, each.value + 10) # /24

  map_public_ip_on_launch = false
  tags = {
    Name             = "${var.name}-data-${each.key}"
    "silicon/subnet" = "data"
  }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-public" }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "door" {
  for_each       = local.zones
  subnet_id      = aws_subnet.door[each.key].id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table_association" "servers" {
  for_each       = local.zones
  subnet_id      = aws_subnet.servers[each.key].id
  route_table_id = aws_route_table.public.id
}

# No route to the internet in this one.
resource "aws_route_table" "data" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-data" }
}

resource "aws_route_table_association" "data" {
  for_each       = local.zones
  subnet_id      = aws_subnet.data[each.key].id
  route_table_id = aws_route_table.data.id
}

# Free. Files and image layers stay inside AWS's own network.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.public.id]
  tags              = { Name = "${var.name}-s3" }
}

output "vpc_id" {
  value = aws_vpc.this.id
}

output "server_subnet_ids" {
  value = [for k in keys(local.zones) : aws_subnet.servers[k].id]
}

output "data_subnet_ids" {
  value = [for k in keys(local.zones) : aws_subnet.data[k].id]
}

output "data_cidrs" {
  description = "Networks that Postgres and Valkey sit in"
  value       = [for k in keys(local.zones) : aws_subnet.data[k].cidr_block]
}

output "s3_cidrs" {
  description = "Addresses of S3 in this region, as AWS lists them for the gateway endpoint"
  value       = sort(aws_vpc_endpoint.s3.cidr_blocks)
}

output "door_cidrs" {
  description = "Networks the load balancers sit in"
  value       = [for k in keys(local.zones) : aws_subnet.door[k].cidr_block]
}

output "zones" {
  value = [for k in keys(local.zones) : aws_subnet.servers[k].availability_zone]
}
