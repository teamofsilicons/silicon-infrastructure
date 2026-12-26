# One small server for older programs of ours that don't run in the cluster. It lies in the cluster's network, because the shared Postgres can be
# reached only from there. Only the web gets in, on 80 and 443. There is no SSH: people come in with AWS Session Manager.
#
# It gets nowhere else by itself: the cluster and the database let in only firewalls that they name, and only the database names this one.
# Its role reads the secrets under /silicon/small-server and nothing else of ours. The cluster can't read those.
#
# This folder only adds things. It changes one thing of another folder: the database gets a rule more, for this server on 5432.
# Price in Mumbai: about 13 dollars a month. Its databases are made with move/new-database.sh (LIMIT_SECONDS), not here.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/8-small-server.tfstate"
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

variable "type" {
  description = "A normal ARM server. Changing it stops the server for a minute or two"
  type        = string
  default     = "t4g.small"
}

variable "disk_gb" {
  description = "It can grow later without a stop, but never shrink"
  type        = number
  default     = 12
}

variable "more_processor" {
  description = <<-EOT
    Off: it may use the processor time that it has saved, then it gets slower (20 percent of each processor). A new server has saved nothing yet.
    On: it is always fast, and AWS charges what goes beyond, a few cents an hour. Only for the hours of a move. Changing it stops nothing.
  EOT
  type        = bool
  default     = false
}

variable "may_store" {
  description = "Secrets that it may write itself, for example [\"app/SETTINGS\"]. Only while an app moves in: afterwards empty again, so it only reads"
  type        = set(string)
  default     = []
  validation {
    condition     = alltrue([for n in var.may_store : can(regex("^[a-z][a-z0-9_-]*/[A-Z][A-Z0-9_]*$", n))])
    error_message = "Name each one exactly, like app/NAME, without *."
  }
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
  base       = data.terraform_remote_state.base.outputs.for_cluster
  name       = "${local.base.name}-small-server"
  secrets    = "/silicon/small-server"
  parameters = "arn:aws:ssm:${local.base.region}:${data.aws_caller_identity.current.account_id}:parameter${local.secrets}"
}

# ---- where the database is ----

data "aws_db_instance" "shared" {
  db_instance_identifier = local.base.name
}

data "aws_security_group" "database" {
  vpc_id = local.base.vpc_id
  name   = "${local.base.name}-database"
}

# The same zone as the database: the way is shortest, and AWS charges nothing for it.
data "aws_subnets" "near_the_database" {
  filter {
    name   = "subnet-id"
    values = local.base.server_subnet_ids
  }
  filter {
    name   = "availability-zone"
    values = [data.aws_db_instance.shared.availability_zone]
  }
}

# ---- firewall ----

resource "aws_security_group" "server" {
  name        = local.name
  description = "The small server: only the web gets in"
  vpc_id      = local.base.vpc_id
  tags        = { Name = local.name } # never the tag silicon/servers: with it the cluster would give this firewall to its own servers
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = { http = 80, https = 443 }
  security_group_id = aws_security_group.server.id
  description       = "The web: ${each.key}"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

resource "aws_vpc_security_group_egress_rule" "out" {
  security_group_id = aws_security_group.server.id
  description       = "Out to everywhere"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_vpc_security_group_ingress_rule" "database" {
  security_group_id            = data.aws_security_group.database.id
  description                  = "Postgres from the small server"
  referenced_security_group_id = aws_security_group.server.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# ---- role ----

resource "aws_iam_role" "server" {
  name        = local.name
  description = "The small server: Session Manager, and its own secrets"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# Of AWS's two policies for Session Manager this is the one without secrets. The better known one, AmazonSSMManagedInstanceCore, may read all of them.
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedEC2InstanceDefaultPolicy"
}

resource "aws_iam_role_policy" "server" {
  name = "needs"
  role = aws_iam_role.server.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Sid = "ItsOwnSecrets", Effect = "Allow", Action = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"], Resource = ["${local.parameters}/*"] },
      ], length(var.may_store) == 0 ? [] : [
      { Sid = "WhileAnAppMovesIn", Effect = "Allow", Action = ["ssm:PutParameter"], Resource = [for n in sort(var.may_store) : "${local.parameters}/${n}"] },
    ])
  })
}

resource "aws_iam_instance_profile" "server" {
  name = local.name
  role = aws_iam_role.server.name
}

# ---- server ----

# Ubuntu 24.04 of Canonical. Session Manager is in it already.
data "aws_ssm_parameter" "image" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "server" {
  ami                     = data.aws_ssm_parameter.image.insecure_value
  instance_type           = var.type
  subnet_id               = one(data.aws_subnets.near_the_database.ids)
  vpc_security_group_ids  = [aws_security_group.server.id]
  iam_instance_profile    = aws_iam_instance_profile.server.name
  ebs_optimized           = true
  disable_api_termination = true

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

  tags        = { Name = local.name }
  volume_tags = { Name = local.name, project = "silicon-pods", "silicon-environment" = "production" }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [ami, subnet_id] # neither a newer image nor a database in another zone may replace it
  }

  depends_on = [aws_iam_role_policy.server, aws_iam_role_policy_attachment.session_manager]
}

resource "aws_eip" "server" {
  domain   = "vpc"
  instance = aws_instance.server.id
  tags     = { Name = local.name }

  lifecycle {
    prevent_destroy = true # names lead to it
  }
}

output "server" {
  description = "For Session Manager, and for the names at Namecheap or Cloudflare"
  value       = { region = local.base.region, instance_id = aws_instance.server.id, address = aws_eip.server.public_ip }
}

output "secrets" {
  description = "Its programs' secrets lie here: SECRETS/APP/NAME. new-database.sh stores the addresses of the databases there"
  value       = local.secrets
}
