# Off: nobody has run this folder. A small server in the old region, only for the days of the move. It reads the old databases on Amazon RDS and
# puts the copies into the backup bucket. `terraform destroy` here takes it away again.
#
# Nobody can call it: it has no key and no program that listens. Whoever may use AWS Session Manager in our account can work on it.
# It joins firewall groups that exist already, because the old databases let only those in. So no existing rule changes.
# Its role reads only the named secrets and only adds files to one folder of one bucket.
# Price: less than 1 cent an hour. The restored database costs as much as the live one, as long as it exists.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  backend "s3" {
    key          = "production/7-helper.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}

variable "region" {
  description = "Where the old databases are"
  type        = string
}

variable "subnet_id" {
  description = "A subnet of the old databases' network that leads to the internet"
  type        = string
}

variable "firewall_groups" {
  description = "Security groups that the old databases let in"
  type        = list(string)
  validation {
    condition     = length(var.firewall_groups) > 0 && length(var.firewall_groups) <= 5 && alltrue([for g in var.firewall_groups : startswith(g, "sg-")])
    error_message = "AWS allows one to five groups, each like sg-0123."
  }
}

variable "secret_arns" {
  description = "The secrets with the old databases' main passwords. It may read these and no others. Empty: no secret at all"
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for a in var.secret_arns : can(regex("^arn:aws:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[^*?]+$", a))])
    error_message = "Name every secret with its whole ARN, without * or ?."
  }
}

variable "key_arns" {
  description = "Only if a secret or the bucket is encrypted with a KMS key of our own"
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for a in var.key_arns : can(regex("^arn:aws:kms:[a-z0-9-]+:[0-9]{12}:key/[0-9a-f-]+$", a))])
    error_message = "Name every key with its whole ARN."
  }
}

variable "bucket" {
  description = "The backup bucket for the copies"
  type        = string
}

variable "folder" {
  description = "It may only add files below this folder of the bucket"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9/_-]*[a-z0-9]$", var.folder))
    error_message = "A name like move/databases, without a slash at the ends."
  }
}

variable "type" {
  description = "The smallest ARM type has 0.5 GB of memory, too little for the tools of Postgres. This one has 1 GB"
  type        = string
  default     = "t4g.micro"
}

variable "disk_gb" {
  type    = number
  default = 20
}

variable "restored" {
  description = <<-EOT
    Off when null. A throwaway copy of one old database, made from a snapshot. Briefcase needs it: its row rules hide rows even from the main
    user, and only in a copy may that user get the right to skip them. The snapshot is made by hand, so it stays as a backup when this folder is destroyed.
    The copy keeps the main password that the live database had when the snapshot was made.
  EOT
  type = object({
    snapshot       = string
    type           = string # like db.t4g.small
    subnet_group   = string
    firewall_group = string # must let the helper in
  })
  default = null
}

provider "aws" {
  region              = var.region
  allowed_account_ids = var.account_id == null ? null : [var.account_id]
  default_tags {
    tags = { project = "silicon-pods", "silicon-environment" = "production" }
  }
}

locals {
  name = "silicon-move-helper"
}

resource "aws_iam_role" "helper" {
  name        = local.name
  description = "For the days of the move: reads the old databases' main passwords and stores the copies"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# So that Session Manager can reach it. AWS's own policy also lets it read Parameter Store, so that is closed again below.
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.helper.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "helper" {
  name = "only-the-move"
  role = aws_iam_role.helper.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Sid = "Copies", Effect = "Allow", Action = ["s3:PutObject", "s3:AbortMultipartUpload"], Resource = ["arn:aws:s3:::${var.bucket}/${var.folder}/*"] },
      { Sid = "NoOtherSettings", Effect = "Deny", Action = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"], Resource = ["*"] },
      ], length(var.secret_arns) == 0 ? [] : [
      { Sid = "Passwords", Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = var.secret_arns },
      ], length(var.key_arns) == 0 ? [] : [
      { Sid = "Keys", Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.key_arns },
    ])
  })
}

resource "aws_iam_instance_profile" "helper" {
  name = local.name
  role = aws_iam_role.helper.name
}

# Amazon Linux 2023. Session Manager is in it already.
data "aws_ssm_parameter" "image" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_instance" "helper" {
  ami                         = data.aws_ssm_parameter.image.insecure_value
  instance_type               = var.type
  subnet_id                   = var.subnet_id
  vpc_security_group_ids      = var.firewall_groups
  iam_instance_profile        = aws_iam_instance_profile.helper.name
  associate_public_ip_address = true # only for its own calls to AWS: the network there has no other way out for sure
  ebs_optimized               = true

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    encrypted             = true
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    delete_on_termination = true
  }

  tags        = { Name = local.name }
  volume_tags = { Name = local.name, project = "silicon-pods" }

  lifecycle {
    ignore_changes = [ami] # a newer image must not replace it in the middle of the move
  }

  depends_on = [aws_iam_role_policy.helper, aws_iam_role_policy_attachment.session_manager]
}

resource "aws_db_instance" "restored" {
  count                      = var.restored == null ? 0 : 1
  identifier                 = "silicon-move-restored"
  snapshot_identifier        = var.restored.snapshot # encrypted if the snapshot is
  instance_class             = var.restored.type
  db_subnet_group_name       = var.restored.subnet_group
  vpc_security_group_ids     = [var.restored.firewall_group]
  publicly_accessible        = false
  multi_az                   = false
  auto_minor_version_upgrade = false
  apply_immediately          = true

  # Only a copy for a few hours: nothing of it is kept.
  backup_retention_period  = 0
  delete_automated_backups = true
  skip_final_snapshot      = true
  deletion_protection      = false

  timeouts {
    create = "90m"
  }
}

output "restored_database" {
  description = "The address of the restored copy, or null"
  value       = one(aws_db_instance.restored[*].address)
}

output "helper" {
  description = "For Session Manager"
  value       = { region = var.region, instance_id = aws_instance.helper.id }
}
