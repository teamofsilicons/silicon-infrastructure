# Beetle's server, made from an image of the one it had before. It lies in the cluster's network, so its calls to our apps stay inside AWS.
#
# Its users' AIs run programs on it. Beetle puts a wall around each user, and this folder one around the whole server:
#   - In: only the web, on 80 and 443. People come in with AWS Session Manager; `ssh` and `rsync` can go through that too. While it moves: `ssh_from`.
#   - Out: first nothing (`way_out`), then the whole internet, but nothing in our own networks. So it reaches our apps by their public entrance like
#     everybody else, and it can't even try the database, a pod or another server. Those don't let it in either.
#   - Its role is for Session Manager only: no secret, no file, nothing of the cluster.
#
# Why nothing out at first: the image holds all sign-ins, and the old server may still run. If a copied program renews one, the live one stops being valid.
# Beetle itself waits as well, until its manager makes the file /etc/beetle-may-start. Session Manager needs a way out too, so until then only `ssh_from`
# leads in; afterwards its program must be started again once, or it asks again only after up to an hour.
#
# This folder only adds things, and nothing in another folder. Price in Mumbai with 200 GB: about 62 dollars a month with m6a.large, 87 with t3.large, where
# processor time beyond 30 percent costs extra. Copies and traffic apart.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/10-beetle.tfstate"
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

variable "image" {
  description = "The image of the old server, copied to this region. Later images change nothing: the server keeps its disk"
  type        = string
  validation {
    condition     = can(regex("^ami-[0-9a-f]{8,17}$", var.image))
    error_message = "The number of an image, ami-..."
  }
}

variable "disk_gb" {
  description = "At least as much as the image has. It can grow later without a stop, but never shrink"
  type        = number
}

variable "type" {
  description = "Intel or AMD, never ARM: the image is made for them. Changing it stops the server for a minute or two"
  type        = string
  default     = "t3.large"
  validation {
    condition     = can(regex("^(t3|t3a|m[5-8][ai]|m5|m7i-flex)\\.", var.type))
    error_message = "This type can't start an Intel image."
  }
}

variable "more_processor" {
  description = "Only for t3 and t3a. On: always fast, and AWS charges what goes beyond the saved time, 5 cents an hour for each processor. Changing it stops nothing"
  type        = bool
  default     = false
}

variable "way_out" {
  description = "Off until the old server has stopped for good, or its manager has switched the programs off that may not run twice"
  type        = bool
  default     = false
}

variable "ssh_from" {
  description = "Single addresses that may use SSH while it moves. Afterwards empty again. The real ones belong only into the ignored settings file"
  type        = set(string)
  default     = []
  validation {
    condition     = alltrue([for a in var.ssh_from : can(regex("/32$", a)) && can(cidrhost(a, 0))])
    error_message = "Single addresses only, like 192.0.2.7/32."
  }
}

variable "copies" {
  description = "A copy of the whole disk each night, and how many are kept. 0: none"
  type        = number
  default     = 7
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

locals {
  base = data.terraform_remote_state.base.outputs.for_cluster
  name = "${local.base.name}-beetle"

  # Every address except 10.0.0.0/8, where our own networks lie. A firewall at AWS can only allow, so this calculates the eight ranges that are left:
  # going from the whole down to 10.0.0.0/8, at each step the half that doesn't contain it.
  internet = [for i in range(1, 9) : cidrsubnet("0.0.0.0/0", i, floor(10 / pow(2, 8 - i)) % 2 == 0 ? floor(10 / pow(2, 8 - i)) + 1 : floor(10 / pow(2, 8 - i)) - 1)]
}

# ---- where the database is: the same zone as most of what it calls ----

data "aws_db_instance" "shared" {
  db_instance_identifier = local.base.name
}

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
  description = "Beetle: the web gets in, nothing gets into our own networks"
  vpc_id      = local.base.vpc_id
  tags        = { Name = local.name } # never the tag silicon/servers: with it the cluster would give this firewall to its own servers

  lifecycle {
    precondition {
      condition     = startswith(local.base.network_cidr, "10.")
      error_message = "Our network doesn't lie in 10.0.0.0/8 any more, so the way out must be calculated differently."
    }
  }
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

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  for_each          = var.ssh_from
  security_group_id = aws_security_group.server.id
  description       = "SSH, only while it moves"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
}

resource "aws_vpc_security_group_egress_rule" "internet" {
  for_each          = var.way_out ? toset(local.internet) : toset([])
  security_group_id = aws_security_group.server.id
  description       = "Out to the internet, not into our own networks"
  cidr_ipv4         = each.value
  ip_protocol       = "-1"
}

# ---- role ----

resource "aws_iam_role" "server" {
  name        = local.name
  description = "Beetle: Session Manager and nothing else"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# The one of AWS's two policies for Session Manager that can't read secrets, see ../8-small-server
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedEC2InstanceDefaultPolicy"
}

resource "aws_iam_instance_profile" "server" {
  name = local.name
  role = aws_iam_role.server.name
}

# ---- server ----

resource "aws_instance" "server" {
  ami                     = var.image
  instance_type           = var.type
  subnet_id               = one(data.aws_subnets.near_the_database.ids)
  vpc_security_group_ids  = [aws_security_group.server.id]
  iam_instance_profile    = aws_iam_instance_profile.server.name
  ebs_optimized           = true
  disable_api_termination = true

  dynamic "credit_specification" { # the other types always have all of their processor time
    for_each = startswith(var.type, "t") ? [1] : []
    content {
      cpu_credits = var.more_processor ? "unlimited" : "standard"
    }
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # so a program behind one of Beetle's walls doesn't get the server's role
  }

  root_block_device {
    encrypted             = true
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    delete_on_termination = false # people's data
  }

  # Runs at every start before the network counts as ready, and Beetle's service waits for the network.
  user_data = <<-EOT
    #cloud-config
    bootcmd:
      - mkdir -p /etc/systemd/system/beetle.service.d
      - printf '[Unit]\nConditionPathExists=/etc/beetle-may-start\n' > /etc/systemd/system/beetle.service.d/hold.conf
      - systemctl daemon-reload
  EOT

  tags        = { Name = local.name }
  volume_tags = { Name = local.name, project = "silicon-pods", "silicon-environment" = "production" }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [ami, subnet_id, user_data] # nothing may replace it: the data is on its disk
  }

  depends_on = [aws_iam_role_policy_attachment.session_manager]
}

resource "aws_eip" "server" {
  domain   = "vpc"
  instance = aws_instance.server.id
  tags     = { Name = local.name }

  lifecycle {
    prevent_destroy = true # names lead to it
  }
}

# ---- a copy of the disk each night ----

resource "aws_iam_role" "copies" {
  count       = var.copies > 0 ? 1 : 0
  name        = "${local.name}-copies"
  description = "Makes and deletes the nightly copies of Beetle's disk"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "dlm.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "copies" {
  count      = var.copies > 0 ? 1 : 0
  role       = aws_iam_role.copies[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

resource "aws_dlm_lifecycle_policy" "copies" {
  count              = var.copies > 0 ? 1 : 0
  description        = "Beetle each night"
  execution_role_arn = aws_iam_role.copies[0].arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]
    target_tags    = { Name = local.name }
    schedule {
      name      = "each night"
      copy_tags = true
      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["21:30"] # 03:00 in India
      }
      retain_rule {
        count = var.copies
      }
    }
  }
  tags = { Name = "${local.name}-copies" }
}

output "server" {
  description = "For Session Manager, and for the name at Namecheap"
  value       = { region = local.base.region, instance_id = aws_instance.server.id, address = aws_eip.server.public_ip }
}
