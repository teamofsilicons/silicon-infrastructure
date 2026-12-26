# The server that checks Linux packages for Apps. It starts strangers' programs, each in a container without a network, so it's locked away:
#
#   - It has a network of its own. One private line leads to the cluster's network, and only for the servers of the cluster. There is no way to the
#     databases from here, not even a closed one.
#   - In: only 4312, and only from the cluster's normal servers. That among those only Apps may go there is a rule in the chart (`packageChecker`).
#   - Out: only HTTPS, for updates, images and Session Manager. Into our own network only answers.
#   - Its role reads one secret, the token that Apps shows when it calls. No files, no other secret.
#
# There is no SSH: people come in with AWS Session Manager. The program on it belongs to Apps (`runner/` and `deploy/install.py` in its repo).
# It keeps nothing, so nothing here needs a backup.
#
# This folder only adds things. In the cluster's network that is one line in the table of ways, to this one address.
# Afterwards: `package_checker_address` in ../2-cluster = the output `address`, then argocd/install/setup.sh, then Apps' setting APPS_RUNNER_URL.
# Price in Mumbai: about 15 dollars a month. The line costs nothing, traffic between two zones 1 cent for each GB.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/9-checker.tfstate"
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

variable "cidr" {
  description = "The checker's own network. It must not overlap with ours"
  type        = string
  default     = "10.40.0.0/26"
}

variable "type" {
  description = "Intel or AMD, never ARM: the checks of the other three systems are built on it"
  type        = string
  default     = "t3.micro"
}

variable "disk_gb" {
  type    = number
  default = 30
}

variable "more_processor" {
  description = <<-EOT
    Off: it may use the processor time that it has saved, then it gets slower (10 percent of each processor). A new server has saved nothing yet, and
    a check that takes longer than 25 seconds fails. On: always fast, and AWS charges what goes beyond, a few cents an hour. Changing it stops nothing.
  EOT
  type        = bool
  default     = false
}

provider "aws" {
  region              = local.base.region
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

data "aws_caller_identity" "current" {}

locals {
  base    = data.terraform_remote_state.base.outputs.for_cluster
  name    = "${local.base.name}-checker"
  port    = 4312
  address = cidrhost(var.cidr, 10)
  # Where answers go. This server calls from the ports that Linux takes for that. Pods call through their server, and that one takes any port from 1024
  # on (`snatPolicy: Random`). With fewer ports open, some of Apps' calls would get no answer.
  answers         = { from = 32768, to = 60999 }
  answers_to_apps = { from = 1024, to = 65535 }
}

# ---- the cluster's side ----

data "aws_eks_cluster" "this" {
  name = local.base.name
}

data "aws_subnet" "servers" {
  for_each = toset(local.base.server_subnet_ids)
  id       = each.key
}

# All our servers share one table of ways (modules/network).
data "aws_route_table" "servers" {
  subnet_id = local.base.server_subnet_ids[0]
}

locals {
  server_cidrs = sort([for s in data.aws_subnet.servers : s.cidr_block])
}

# ---- its network ----

resource "aws_vpc" "this" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = false
  tags                 = { Name = local.name }

  lifecycle {
    precondition {
      condition     = join(".", slice(split(".", var.cidr), 0, 2)) != join(".", slice(split(".", local.base.network_cidr), 0, 2))
      error_message = "The two networks start with the same two numbers, so their addresses could overlap."
    }
  }
}

# The rule set that everything gets when nobody names one. Empty: nothing in, nothing out.
resource "aws_default_security_group" "closed" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${local.name}-closed" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = local.name }
}

resource "aws_subnet" "this" {
  vpc_id                  = aws_vpc.this.id
  cidr_block              = var.cidr
  availability_zone       = values(data.aws_subnet.servers)[0].availability_zone
  map_public_ip_on_launch = false
  tags                    = { Name = local.name }
  lifecycle {
    ignore_changes = [availability_zone]
  }
}

# The line to the cluster's network
resource "aws_vpc_peering_connection" "cluster" {
  vpc_id      = aws_vpc.this.id
  peer_vpc_id = local.base.vpc_id
  auto_accept = true
  tags        = { Name = local.name }
}

resource "aws_route_table" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = local.name }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.this.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route" "back_to_the_servers" { # not to the databases or the load balancers
  for_each                  = toset(local.server_cidrs)
  route_table_id            = aws_route_table.this.id
  destination_cidr_block    = each.key
  vpc_peering_connection_id = aws_vpc_peering_connection.cluster.id
}

resource "aws_route_table_association" "this" {
  subnet_id      = aws_subnet.this.id
  route_table_id = aws_route_table.this.id
}

resource "aws_route" "to_the_checker" { # the one thing added to the cluster's network
  route_table_id            = data.aws_route_table.servers.id
  destination_cidr_block    = "${local.address}/32"
  vpc_peering_connection_id = aws_vpc_peering_connection.cluster.id
}

# A second lock beside the firewall. The firewall lets it start calls only to 443, and this one lets nothing out to 443 in our own networks: so with both
# there is no port left on which it could start a call to one of our servers.
resource "aws_network_acl" "this" {
  vpc_id     = aws_vpc.this.id
  subnet_ids = [aws_subnet.this.id]
  tags       = { Name = local.name }

  dynamic "ingress" {
    for_each = local.server_cidrs
    content {
      rule_no    = 100 + ingress.key
      action     = "allow"
      protocol   = "tcp"
      cidr_block = ingress.value
      from_port  = local.port
      to_port    = local.port
    }
  }
  ingress {
    rule_no    = 200
    action     = "deny"
    protocol   = "-1"
    cidr_block = "10.0.0.0/8"
    from_port  = 0
    to_port    = 0
  }
  ingress { # answers from the internet
    rule_no    = 300
    action     = "allow"
    protocol   = "tcp"
    cidr_block = "0.0.0.0/0"
    from_port  = local.answers.from
    to_port    = local.answers.to
  }

  dynamic "egress" { # answers to Apps
    for_each = local.server_cidrs
    content {
      rule_no    = 100 + egress.key
      action     = "allow"
      protocol   = "tcp"
      cidr_block = egress.value
      from_port  = local.answers_to_apps.from
      to_port    = local.answers_to_apps.to
    }
  }
  egress {
    rule_no    = 200
    action     = "deny"
    protocol   = "-1"
    cidr_block = "10.0.0.0/8"
    from_port  = 0
    to_port    = 0
  }
  egress {
    rule_no    = 300
    action     = "allow"
    protocol   = "tcp"
    cidr_block = "0.0.0.0/0"
    from_port  = 443
    to_port    = 443
  }
}

# ---- firewall ----

resource "aws_security_group" "this" {
  name        = local.name
  description = "Package checker: only Apps gets in, only HTTPS gets out"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = local.name }
}

resource "aws_vpc_security_group_ingress_rule" "apps" {
  security_group_id            = aws_security_group.this.id
  description                  = "From the normal servers of the cluster. That only Apps may call is a rule in the cluster"
  referenced_security_group_id = data.aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = local.port
  to_port                      = local.port
  depends_on                   = [aws_vpc_peering_connection.cluster] # a group of another network counts only through the line
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.this.id
  description       = "Updates, images, Session Manager"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# ---- role ----

resource "aws_iam_role" "this" {
  name        = local.name
  description = "Package checker: Session Manager, and the token that Apps shows"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# The one of AWS's two policies for Session Manager that can't read secrets, see ../8-small-server
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.this.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedEC2InstanceDefaultPolicy"
}

resource "aws_iam_role_policy" "this" {
  name = "needs"
  role = aws_iam_role.this.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "TheTokenThatAppsShows"
      Effect   = "Allow"
      Action   = ["ssm:GetParameter"]
      Resource = ["arn:aws:ssm:${local.base.region}:${data.aws_caller_identity.current.account_id}:parameter/silicon/production/apps/APPS_RUNNER_TOKEN"]
    }]
  })
}

resource "aws_iam_instance_profile" "this" {
  name = local.name
  role = aws_iam_role.this.name
}

# ---- server ----

data "aws_ssm_parameter" "image" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_instance" "this" {
  ami                         = data.aws_ssm_parameter.image.insecure_value
  instance_type               = var.type
  subnet_id                   = aws_subnet.this.id
  private_ip                  = local.address
  vpc_security_group_ids      = [aws_security_group.this.id]
  iam_instance_profile        = aws_iam_instance_profile.this.name
  associate_public_ip_address = true # only for its own calls: nothing gets in by it
  disable_api_termination     = true

  credit_specification {
    cpu_credits = var.more_processor ? "unlimited" : "standard"
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # so a program in a container doesn't get the server's role
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = var.disk_gb
  }

  # AWS needs a few seconds to spread a new role. Session Manager's program asks once at the start and then sleeps for up to an hour, so it starts again here.
  user_data = <<-EOT
    #!/bin/bash
    set -uo pipefail; umask 077
    for i in $(seq 1 60); do aws sts get-caller-identity > /dev/null 2>&1 && break; sleep 5; done
    systemctl restart amazon-ssm-agent
    for i in 1 2 3; do dnf install -y python3 python3-pip tar gzip docker && break; sleep 20; done
    systemctl enable --now docker
  EOT

  tags        = { Name = local.name }
  volume_tags = { Name = local.name, project = "silicon-pods", "silicon-environment" = "production" }

  lifecycle {
    ignore_changes = [ami, user_data] # a newer image must not replace it by itself
  }

  depends_on = [aws_iam_role_policy.this, aws_iam_role_policy_attachment.session_manager, aws_route.internet, aws_network_acl.this]
}

output "address" {
  description = "For package_checker_address in ../2-cluster, and for Apps' setting APPS_RUNNER_URL"
  value       = local.address
}

output "instance_id" {
  description = "For Session Manager"
  value       = aws_instance.this.id
}
