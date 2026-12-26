# The Kubernetes cluster. EKS Auto Mode: AWS starts, updates and replaces the servers by itself, and looks after the network,
# DNS, disks and load balancers inside the cluster. Which servers it may start is in platform/ (node pools), not here.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "name" {
  type = string
}

variable "environment" {
  type = string
}

variable "kubernetes_version" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "admin_networks" {
  description = "Networks from which people reach the cluster's control address. Empty: only from inside our own network"
  type        = list(string)
}

variable "admins" {
  description = "AWS roles or users that may do everything in the cluster"
  type        = list(string)
}

data "aws_partition" "current" {}

locals {
  partition = data.aws_partition.current.partition
  aws_policies = {
    cluster = ["AmazonEKSClusterPolicy", "AmazonEKSComputePolicy", "AmazonEKSBlockStoragePolicyV2", "AmazonEKSLoadBalancingPolicy", "AmazonEKSNetworkingPolicy"]
    servers = ["AmazonEKSWorkerNodeMinimalPolicy", "AmazonEC2ContainerRegistryPullOnly"]
  }
  # AWS writes this in the policies for its own rights. The two $ keep Terraform from reading it as its own.
  own_cluster = "$${aws:PrincipalTag/eks:eks-cluster-name}"
}

# ---- roles ----

resource "aws_iam_role" "cluster" {
  name        = "${var.name}-cluster"
  description = "The cluster itself: starts servers, disks and load balancers"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "eks.amazonaws.com" }, Action = ["sts:AssumeRole", "sts:TagSession"] }]
  })
}

resource "aws_iam_role_policy_attachment" "cluster" {
  for_each   = toset(local.aws_policies.cluster)
  role       = aws_iam_role.cluster.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/${each.key}"
}

# AWS's own policies don't let the cluster set tags of ours. Without the tag `project` the servers would be missing in the budget.
# From https://docs.aws.amazon.com/eks/latest/userguide/auto-cluster-iam-role.html#tag-prop
resource "aws_iam_role_policy" "tags" {
  name = "our-tags"
  role = aws_iam_role.cluster.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Servers"
        Effect   = "Allow"
        Action   = ["ec2:CreateFleet", "ec2:RunInstances", "ec2:CreateLaunchTemplate"]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestTag/eks:eks-cluster-name" = local.own_cluster }
          StringLike   = { "aws:RequestTag/eks:kubernetes-node-class-name" = "*", "aws:RequestTag/eks:kubernetes-node-pool-name" = "*" }
        }
      },
      {
        Sid       = "Disks"
        Effect    = "Allow"
        Action    = ["ec2:CreateVolume", "ec2:CreateSnapshot"]
        Resource  = ["arn:${local.partition}:ec2:*:*:volume/*", "arn:${local.partition}:ec2:*:*:snapshot/*"]
        Condition = { StringEquals = { "aws:RequestTag/eks:eks-cluster-name" = local.own_cluster } }
      },
      {
        Sid      = "Network"
        Effect   = "Allow"
        Action   = "ec2:CreateNetworkInterface"
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestTag/eks:eks-cluster-name" = local.own_cluster }
          StringLike   = { "aws:RequestTag/eks:kubernetes-cni-node-name" = "*" }
        }
      },
      {
        Sid    = "LoadBalancers"
        Effect = "Allow"
        Action = [
          "elasticloadbalancing:CreateLoadBalancer", "elasticloadbalancing:CreateTargetGroup", "elasticloadbalancing:CreateListener",
          "elasticloadbalancing:CreateRule", "ec2:CreateSecurityGroup",
        ]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestTag/eks:eks-cluster-name" = local.own_cluster } }
      },
      {
        Sid       = "ChangeOwnTags"
        Effect    = "Allow"
        Action    = ["ec2:CreateTags", "ec2:DeleteTags", "elasticloadbalancing:AddTags", "elasticloadbalancing:RemoveTags"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:ResourceTag/eks:eks-cluster-name" = local.own_cluster } }
      },
      {
        # AWS's policy only covers the cluster's own firewall. The load balancer must also be let in to the servers for live calls.
        Sid      = "LetTheLoadBalancerReachTheCallServers"
        Effect   = "Allow"
        Action   = ["ec2:AuthorizeSecurityGroupIngress", "ec2:RevokeSecurityGroupIngress"]
        Resource = aws_security_group.calls.arn
      },
    ]
  })
}

resource "aws_iam_role" "servers" {
  name        = "${var.name}-servers"
  description = "The servers: may join the cluster and fetch images, nothing else"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = ["sts:AssumeRole"] }]
  })
}

resource "aws_iam_role_policy_attachment" "servers" {
  for_each   = toset(local.aws_policies.servers)
  role       = aws_iam_role.servers.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/${each.key}"
}

# ---- cluster ----

resource "aws_eks_cluster" "this" {
  name                          = var.name
  version                       = var.kubernetes_version
  role_arn                      = aws_iam_role.cluster.arn
  bootstrap_self_managed_addons = false
  deletion_protection           = true
  enabled_cluster_log_types     = [] # costs money per GB. Switch on only while looking for a problem

  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = false
  }

  # Auto Mode. No server pools of AWS's own: those use larger servers and never ones with bursts or Spot.
  compute_config {
    enabled = true
  }
  kubernetes_network_config {
    elastic_load_balancing {
      enabled = true
    }
  }
  storage_config {
    block_storage {
      enabled = true
    }
  }

  upgrade_policy {
    support_type = "STANDARD" # the default, EXTENDED, costs six times as much once a version is 14 months old
  }

  vpc_config {
    subnet_ids              = slice(var.subnet_ids, 0, 2) # AWS refuses another zone here later. The servers still start in all zones (platform/)
    endpoint_private_access = true
    endpoint_public_access  = length(var.admin_networks) > 0
    public_access_cidrs     = length(var.admin_networks) > 0 ? var.admin_networks : null
  }

  depends_on = [aws_iam_role_policy_attachment.cluster]

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_eks_access_entry" "admin" {
  for_each      = toset(var.admins)
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = each.key
}

resource "aws_eks_access_policy_association" "admin" {
  for_each      = toset(var.admins)
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_eks_access_entry.admin[each.key].principal_arn
  policy_arn    = "arn:${local.partition}:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
  access_scope {
    type = "cluster"
  }
}

# Servers with our own role may join.
resource "aws_eks_access_entry" "servers" {
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_iam_role.servers.arn
  type          = "EC2"
}

resource "aws_eks_access_policy_association" "servers" {
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_eks_access_entry.servers.principal_arn
  policy_arn    = "arn:${local.partition}:eks::aws:cluster-access-policy/AmazonEKSAutoNodePolicy"
  access_scope {
    type = "cluster"
  }
}

# ---- firewalls ----

# Normal servers use the firewall that EKS makes: everything between servers and the cluster, nothing from outside. The
# cluster adds the load balancer by itself. platform/ finds it by these two tags.
locals {
  cluster_firewall = aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
}

resource "aws_ec2_tag" "firewall" {
  for_each    = { "silicon/servers" = "normal", "silicon-environment" = var.environment }
  resource_id = local.cluster_firewall
  key         = each.key
  value       = each.value
}

# Servers for live calls: three openings to the internet, and no way to the database, which only knows the firewall above.
# This costs nothing while no such server runs.
resource "aws_security_group" "calls" {
  name        = "${var.name}-calls"
  description = "Servers for live calls"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name}-calls", "silicon/servers" = "calls" }
}

resource "aws_vpc_security_group_ingress_rule" "calls" {
  for_each = {
    media-udp = { protocol = "udp", from = 7882, to = 7892 }
    turn-udp  = { protocol = "udp", from = 3478, to = 3478 }
    media-tcp = { protocol = "tcp", from = 7881, to = 7881 }
  }
  security_group_id = aws_security_group.calls.id
  description       = "Live calls: ${each.key}"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = each.value.protocol
  from_port         = each.value.from
  to_port           = each.value.to
}

resource "aws_vpc_security_group_ingress_rule" "calls_from_cluster" {
  security_group_id            = aws_security_group.calls.id
  description                  = "The cluster and our normal servers"
  referenced_security_group_id = local.cluster_firewall
  ip_protocol                  = "-1"
}

resource "aws_vpc_security_group_egress_rule" "calls" {
  security_group_id = aws_security_group.calls.id
  description       = "Out to everywhere"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_vpc_security_group_ingress_rule" "cluster_from_calls" {
  security_group_id            = local.cluster_firewall
  description                  = "Call servers talk to the control address of the cluster"
  referenced_security_group_id = aws_security_group.calls.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

# The programs on the call servers belong to Ring. They talk to Ring's own pods on our normal servers, and to each other.
resource "aws_vpc_security_group_ingress_rule" "cluster_from_ring" {
  for_each = {
    ring-server = { port = 8081, what = "ring-media to the inner port of ring-server" }
    valkey      = { port = 6379, what = "LiveKit to Valkey" }
  }
  security_group_id            = local.cluster_firewall
  description                  = "Call servers: ${each.value.what}"
  referenced_security_group_id = aws_security_group.calls.id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "calls_from_calls" {
  security_group_id            = aws_security_group.calls.id
  description                  = "Call servers: ring-media to LiveKit on another call server"
  referenced_security_group_id = aws_security_group.calls.id
  ip_protocol                  = "tcp"
  from_port                    = 7880
  to_port                      = 7880
}

output "name" {
  value = aws_eks_cluster.this.name
}

output "firewall_id" {
  description = "Firewall of the normal servers"
  value       = local.cluster_firewall
}

output "server_role" {
  value = aws_iam_role.servers.name
}
