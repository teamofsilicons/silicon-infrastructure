# Part 2 of 2: everything that costs money every month. The cluster, the database, helper programs' roles, logs, alarms.
# Run it after ../1-base. It reads what that part gives out (`for_cluster` in ../1-base/outputs.tf).

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }

  # Bucket and region come from ../../state.tfvars, which is not in Git:
  #   terraform init -backend-config=../../state.tfvars
  backend "s3" {
    key          = "production/2-cluster.tfstate"
    encrypt      = true
    use_lockfile = true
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
data "aws_partition" "current" {}

locals {
  base       = data.terraform_remote_state.base.outputs.for_cluster
  account    = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  parameters = "arn:${local.partition}:ssm:${local.base.region}:${local.account}:parameter/silicon"

  # Helper programs of platform/, which all live in the namespace `platform`.
  helpers = merge(
    {
      # Copies our stored secrets into the cluster. It can't read the keys under /silicon/github.
      external-secrets = [{
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
        Resource = ["${local.parameters}/production/*", "${local.parameters}/practice/*"]
      }]
      # Sends what the programs write to CloudWatch.
      logs = [{
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:DescribeLogStreams", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.apps.arn}:*"]
      }]
    },
    var.certificate_zone == null ? {} : {
      # Proves to Let's Encrypt that a name is ours, with TXT records in the one small zone below.
      cert-manager = [
        { Effect = "Allow", Action = ["route53:GetChange"], Resource = ["arn:${local.partition}:route53:::change/*"] },
        { Effect = "Allow", Action = ["route53:ListHostedZonesByName"], Resource = ["*"] }, # only to find the zone by its name
        { Effect = "Allow", Action = ["route53:ListResourceRecordSets"], Resource = aws_route53_zone.certificates[*].arn },
        {
          Effect    = "Allow"
          Action    = ["route53:ChangeResourceRecordSets"]
          Resource  = aws_route53_zone.certificates[*].arn
          Condition = { "ForAllValues:StringEquals" = { "route53:ChangeResourceRecordSetsRecordTypes" = ["TXT"] } }
        },
      ]
    }
  )

  # Who gets which role in the cluster: "namespace/ServiceAccount" => role.
  sign_ins = merge(
    { for app, role in local.base.roles : "${app}/${app}" => role },
    { for app, role in local.base.roles : "${app}/${app}-watch" => local.base.watch_role },
    # The practice copy runs beside the real one or in a namespace of its own. It has its own ServiceAccount and role.
    merge([for app, role in local.base.practice_roles : { for ns in [app, "${app}-practice"] : "${ns}/${app}-practice" => role }]...),
    { for helper, r in aws_iam_role.helper : "platform/${helper}" => r.arn },
  )
}

module "cluster" {
  source             = "../../modules/cluster"
  name               = local.base.name
  environment        = "production"
  kubernetes_version = var.kubernetes_version
  vpc_id             = local.base.vpc_id
  subnet_ids         = local.base.server_subnet_ids
  admin_networks     = var.admin_networks
  admins             = var.admins
}

resource "aws_eks_pod_identity_association" "this" {
  for_each        = local.sign_ins
  cluster_name    = module.cluster.name
  namespace       = split("/", each.key)[0]
  service_account = split("/", each.key)[1]
  role_arn        = each.value
}

# ---- helper programs ----

resource "aws_iam_role" "helper" {
  for_each    = local.helpers
  name        = "${local.base.name}-${each.key}"
  description = "${each.key} in the cluster"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = { StringEquals = {
        "aws:RequestTag/eks-cluster-name"           = local.base.name
        "aws:RequestTag/kubernetes-namespace"       = "platform"
        "aws:RequestTag/kubernetes-service-account" = each.key
      } }
    }]
  })
}

resource "aws_iam_role_policy" "helper" {
  for_each = local.helpers
  name     = "needs"
  role     = aws_iam_role.helper[each.key].id
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value })
}

resource "aws_cloudwatch_log_group" "apps" {
  name              = "/silicon/production/apps"
  retention_in_days = var.log_days
}

# A small public zone only for certificate proofs, 50 cents a month. At Namecheap somebody points this one name to AWS once,
# and one CNAME per certificate at a name in it (dns_records_for_own_certificates). After that, renewals need nobody.
resource "aws_route53_zone" "certificates" {
  count   = var.certificate_zone == null ? 0 : 1
  name    = var.certificate_zone
  comment = "Only proofs for certificates"
}

# ---- data ----

module "database" {
  source          = "../../modules/database"
  name            = local.base.name
  vpc_id          = local.base.vpc_id
  subnet_ids      = local.base.data_subnet_ids
  firewall_id     = module.cluster.firewall_id
  postgres        = var.postgres_version
  instance_class  = var.database_class
  storage_gb      = var.database_storage_gb
  two_zones       = var.database_two_zones
  backup_days     = var.database_backup_days
  max_connections = var.database_max_connections
}

module "valkey" {
  source      = "../../modules/valkey"
  for_each    = var.valkey_on_aws ? toset(local.base.valkey_apps) : []
  name        = "${local.base.name}-${each.key}"
  vpc_id      = local.base.vpc_id
  subnet_ids  = local.base.data_subnet_ids
  firewall_id = module.cluster.firewall_id
  node_type   = var.valkey_node_type
}

# ---- alarms ----

module "alarms" {
  source          = "../../modules/alarms"
  name            = local.base.name
  emails          = var.alarm_emails
  cluster_name    = module.cluster.name
  database_id     = module.database.id
  database_class  = var.database_class
  max_connections = var.database_max_connections
  log_group       = aws_cloudwatch_log_group.apps.name
  log_gb_a_day    = 1
  load_balancer   = var.load_balancer_ready ? local.base.name : null
}
