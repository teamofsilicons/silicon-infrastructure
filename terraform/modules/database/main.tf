# One Postgres server for all apps. It is private: no public address, and only our normal servers get to it.
# AWS keeps the main password itself (Secrets Manager) and changes it every week. Terraform never sees it.
# Databases and users for the apps are made with move/new-database.sh.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "firewall_id" {
  description = "Who may connect: servers with this firewall"
  type        = string
}

variable "postgres" {
  description = "Main version. Small updates come by themselves"
  type        = string
}

variable "instance_class" {
  type = string
}

variable "storage_gb" {
  type = object({ start = number, most = number })
}

variable "two_zones" {
  description = "A second server in the other zone takes over by itself. Doubles the price"
  type        = bool
}

variable "backup_days" {
  type = number
}

variable "max_connections" {
  type = number
}

resource "aws_db_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "this" {
  name        = "${var.name}-database"
  description = "Postgres"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name}-database" }
}

resource "aws_vpc_security_group_ingress_rule" "servers" {
  security_group_id            = aws_security_group.this.id
  description                  = "Postgres from our normal servers"
  referenced_security_group_id = var.firewall_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_db_parameter_group" "this" {
  name   = "${var.name}-postgres${var.postgres}"
  family = "postgres${var.postgres}"

  parameter {
    name         = "rds.force_ssl" # refuses connections that are not encrypted
    value        = "1"
    apply_method = "pending-reboot" # what AWS reports for it. With another value every plan wants to change it
  }
  parameter {
    name         = "max_connections"
    value        = tostring(var.max_connections)
    apply_method = "pending-reboot"
  }
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_db_instance" "this" {
  identifier     = var.name
  engine         = "postgres"
  engine_version = var.postgres
  instance_class = var.instance_class

  # Never pay for a version that is out of support. AWS then updates the main version instead.
  engine_lifecycle_support = "open-source-rds-extended-support-disabled"

  storage_type          = "gp3"
  allocated_storage     = var.storage_gb.start
  max_allocated_storage = var.storage_gb.most
  storage_encrypted     = true

  username                    = "silicon_admin"
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.this.id]
  parameter_group_name   = aws_db_parameter_group.this.name
  publicly_accessible    = false
  multi_az               = var.two_zones

  backup_retention_period = var.backup_days
  backup_window           = "20:30-21:00" # 02:00 in India
  maintenance_window      = "sun:21:15-sun:21:45"
  copy_tags_to_snapshot   = true

  auto_minor_version_upgrade = true
  apply_immediately          = false
  deletion_protection        = true
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${var.name}-last"

  lifecycle {
    prevent_destroy = true
  }
}

output "id" {
  value = aws_db_instance.this.identifier
}

output "host" {
  value = aws_db_instance.this.address
}

output "main_password_place" {
  description = "Where AWS keeps the main password. Not the password itself"
  value       = one(aws_db_instance.this.master_user_secret[*].secret_arn)
}
