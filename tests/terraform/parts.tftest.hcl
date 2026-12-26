# Single parts, looked at closely.

mock_provider "aws" {
  source = "./mocks"
}

run "network" {
  command = apply
  module {
    source = "../../terraform/modules/network"
  }
  variables {
    name = "test"
    cidr = "10.30.0.0/16"
  }
  assert {
    condition     = alltrue([for s in aws_subnet.data : !s.map_public_ip_on_launch]) && alltrue([for s in aws_subnet.servers : s.map_public_ip_on_launch])
    error_message = "Only servers get public addresses, databases never."
  }
  assert {
    condition     = alltrue([for s in aws_subnet.servers : !contains(keys(s.tags), "kubernetes.io/role/elb")])
    error_message = "Load balancers must not end up between the servers."
  }
  assert {
    condition     = aws_route.internet.route_table_id == aws_route_table.public.id && aws_route.internet.route_table_id != aws_route_table.data.id
    error_message = "The data networks have no way to the internet."
  }
}

run "image_stores" {
  command = plan
  module {
    source = "../../terraform/modules/registry"
  }
  variables {
    repositories = ["silicon/calc", "silicon/calc-renderer"]
    keep         = 20
  }
  assert {
    condition     = alltrue([for r in aws_ecr_repository.this : r.image_tag_mutability == "IMMUTABLE" && r.image_scanning_configuration[0].scan_on_push])
    error_message = "Tags can't change, and every image is scanned."
  }
  assert {
    condition     = alltrue([for p in aws_ecr_lifecycle_policy.this : alltrue([for r in jsondecode(p.policy).rules : r.selection.countType == "imageCountMoreThan" && r.selection.countNumber >= 20])])
    error_message = "Clean up only by count, never by age."
  }
}

run "github_roles" {
  command = apply
  module {
    source = "../../terraform/modules/github"
  }
  variables {
    create_provider        = true
    build_subjects         = { calc = "repo:example@1/silicon-calc@2:ref:refs/heads/main" }
    infrastructure_subject = "repo:example@1/silicon-infrastructure@3:ref:refs/heads/main"
    build_workflows        = ["example/workflows/.github/workflows/deploy.yml@refs/heads/main"]
    repository_arns        = { calc = ["arn:aws:ecr:ap-south-1:000000000000:repository/silicon/calc", "arn:aws:ecr:ap-south-1:000000000000:repository/silicon/calc-renderer"] }
  }
  assert {
    condition     = jsondecode(aws_iam_role.build["calc"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:example@1/silicon-calc@2:ref:refs/heads/main"
    error_message = "Only the exact main branch of the app's own repo."
  }
  assert {
    condition     = tolist(keys(jsondecode(aws_iam_role.build["calc"].assume_role_policy).Statement[0].Condition)) == tolist(["StringEquals"])
    error_message = "Exact comparison only."
  }
  assert {
    condition     = toset(jsondecode(aws_iam_role_policy.build["calc"].policy).Statement[1].Resource) == toset(["arn:aws:ecr:ap-south-1:000000000000:repository/silicon/calc", "arn:aws:ecr:ap-south-1:000000000000:repository/silicon/calc-renderer"])
    error_message = "Push only to the app's own image stores."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.build["calc"].policy).Statement[2].Resource == ["arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/github/release-app"]
    error_message = "Exactly one stored value, the key that starts a release."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.record_release[0].policy).Statement : "${join(",", s.Action)} ${join(",", s.Resource)}"] == ["ecr:DescribeImages arn:aws:ecr:ap-south-1:000000000000:repository/silicon/*", "ssm:GetParameter arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/github/record-key"]
    error_message = "The infrastructure repo may only look at images and read its own key."
  }
}

run "certificates" {
  command = apply
  module {
    source = "../../terraform/modules/certificates"
  }
  variables {
    names = { "backend.hook.teamofsilicons.com" = [], "backend.extend.teamofsilicons.com" = ["api.extend.teamofsilicons.com"] }
    wait  = false
  }
  override_resource {
    target = aws_acm_certificate.this["backend.extend.teamofsilicons.com"]
    values = {
      domain_validation_options = [
        { domain_name = "backend.extend.teamofsilicons.com", resource_record_name = "_1.example.teamofsilicons.com.", resource_record_type = "CNAME", resource_record_value = "_2.acm-validations.aws." },
        { domain_name = "api.extend.teamofsilicons.com", resource_record_name = "_3.example.teamofsilicons.com.", resource_record_type = "CNAME", resource_record_value = "_4.acm-validations.aws." },
      ]
    }
  }
  assert {
    condition     = length(aws_acm_certificate.this) == 2 && join(" ", aws_acm_certificate.this["backend.extend.teamofsilicons.com"].subject_alternative_names) == "api.extend.teamofsilicons.com"
    error_message = "An older name is on the certificate of its app, not on one of its own."
  }
  assert {
    condition     = join(" ", sort([for r in output.records : "${r.for_name}=${r.name}" if endswith(r.for_name, "extend.teamofsilicons.com")])) == "api.extend.teamofsilicons.com=_3.example.teamofsilicons.com backend.extend.teamofsilicons.com=_1.example.teamofsilicons.com"
    error_message = "Each name on a certificate needs its own proof."
  }
  assert {
    condition     = alltrue([for r in output.records : !endswith(r.name, ".") && !endswith(r.value, ".")])
    error_message = "Namecheap wants names without the dot at the end."
  }
}

run "cluster" {
  command = apply
  module {
    source = "../../terraform/modules/cluster"
  }
  variables {
    name               = "test"
    environment        = "production"
    kubernetes_version = "1.37"
    vpc_id             = "vpc-00000000000000000"
    subnet_ids         = ["subnet-00000000000000001", "subnet-00000000000000002", "subnet-00000000000000005"]
    admin_networks     = []
    admins             = ["arn:aws:iam::000000000000:role/example-admin"]
  }
  assert {
    condition     = !aws_eks_cluster.this.vpc_config[0].endpoint_public_access && aws_eks_cluster.this.deletion_protection && aws_eks_cluster.this.upgrade_policy[0].support_type == "STANDARD"
    error_message = "Closed from outside unless somebody names a network, protected, and never at the extended price."
  }
  assert {
    condition     = join(" ", sort(aws_eks_cluster.this.vpc_config[0].subnet_ids)) == "subnet-00000000000000001 subnet-00000000000000002"
    error_message = "The cluster keeps the two zones it was made with. AWS refuses a third one."
  }
  assert {
    condition     = join(" ", sort([for r in aws_vpc_security_group_ingress_rule.calls : "${r.from_port}-${r.to_port}/${r.ip_protocol}"])) == "3478-3478/udp 7881-7881/tcp 7882-7892/udp"
    error_message = "Only these ports are open to the internet, and only on servers for live calls."
  }
  assert {
    condition     = strcontains(aws_iam_role_policy.tags.policy, "$${aws:PrincipalTag/eks:eks-cluster-name}")
    error_message = "AWS fills in the cluster's name in these rights."
  }
}

run "database" {
  command = apply
  module {
    source = "../../terraform/modules/database"
  }
  variables {
    name            = "test"
    vpc_id          = "vpc-00000000000000000"
    subnet_ids      = ["subnet-00000000000000003", "subnet-00000000000000004"]
    firewall_id     = "sg-00000000000000000"
    postgres        = "18"
    instance_class  = "db.t4g.medium"
    storage_gb      = { start = 30, most = 100 }
    two_zones       = false
    backup_days     = 7
    max_connections = 400
  }
  assert {
    condition     = !aws_db_instance.this.publicly_accessible && aws_db_instance.this.storage_encrypted && aws_db_instance.this.deletion_protection && aws_db_instance.this.manage_master_user_password
    error_message = "Private, encrypted, protected, and the main password stays with AWS."
  }
  assert {
    condition     = aws_db_instance.this.engine_lifecycle_support == "open-source-rds-extended-support-disabled"
    error_message = "No extra price for an old version."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.servers.referenced_security_group_id == "sg-00000000000000000" && aws_vpc_security_group_ingress_rule.servers.cidr_ipv4 == null
    error_message = "Only our normal servers may connect."
  }
}

run "alarms" {
  command = apply
  module {
    source = "../../terraform/modules/alarms"
  }
  variables {
    name            = "test"
    emails          = ["alarms@example.com"]
    cluster_name    = "test"
    database_id     = "test"
    database_class  = "db.t4g.medium"
    max_connections = 400
    log_group       = "/test"
    log_gb_a_day    = 1
    load_balancer   = "test"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.this["database-connections"].threshold == 240 && length(aws_cloudwatch_metric_alarm.this) == 10
    error_message = "Mail at 60% of the connections. At most ten alarms in all: these are free."
  }
}

run "valkey" {
  command = apply
  module {
    source = "../../terraform/modules/valkey"
  }
  variables {
    name        = "test"
    vpc_id      = "vpc-00000000000000000"
    subnet_ids  = ["subnet-00000000000000003", "subnet-00000000000000004"]
    firewall_id = "sg-00000000000000000"
    node_type   = "cache.t4g.micro"
  }
  assert {
    condition     = aws_elasticache_replication_group.this.transit_encryption_enabled && startswith(output.address, "rediss://")
    error_message = "Encrypted on the way."
  }
}
