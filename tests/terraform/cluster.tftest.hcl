# Part 2 against a pretend AWS, with made-up results of part 1.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.terraform_remote_state.base
  values = {
    outputs = {
      for_cluster = {
        name               = "silicon-production"
        region             = "ap-south-1"
        domain             = "teamofsilicons.com"
        vpc_id             = "vpc-00000000000000000"
        network_cidr       = "10.30.0.0/16"
        has_nat            = false
        server_subnet_ids  = ["subnet-00000000000000001", "subnet-00000000000000002"]
        data_subnet_ids    = ["subnet-00000000000000003", "subnet-00000000000000004"]
        door_cidrs         = ["10.30.0.0/26", "10.30.0.64/26"]
        data_cidrs         = ["10.30.10.0/24", "10.30.11.0/24"]
        s3_cidrs           = ["198.51.100.0/24"]
        bucket_prefix      = "example"
        existing_buckets   = { briefcase = { files = "example-bucket-of-today" } }
        roles              = { accounts = "arn:aws:iam::000000000000:role/silicon-production-accounts", stream = "arn:aws:iam::000000000000:role/silicon-production-stream" }
        practice_roles     = { accounts = "arn:aws:iam::000000000000:role/silicon-practice-accounts", stream = "arn:aws:iam::000000000000:role/silicon-practice-stream" }
        watch_role         = "arn:aws:iam::000000000000:role/silicon-production-watch"
        ready_certificates = { "backend.accounts.teamofsilicons.com" = "arn:aws:acm:ap-south-1:000000000000:certificate/00000000-0000-0000-0000-000000000000" }
        hosts              = { accounts = "backend.accounts.teamofsilicons.com", stream = "backend.stream.teamofsilicons.com" }
        also_hosts         = { accounts = ["api.accounts.teamofsilicons.com"] }
        valkey_apps        = ["ring"]
        quic_names         = { stream = "quic.stream.teamofsilicons.com" }
      }
    }
  }
}

variables {
  state_bucket   = "example-terraform-state"
  admins         = ["arn:aws:iam::000000000000:role/example-admin"]
  admin_networks = ["203.0.113.7/32"]
  alarm_emails   = ["alarms@example.com"]
}

run "cluster" {
  command = apply
  module {
    source = "../../terraform/production/2-cluster"
  }

  assert {
    condition     = aws_eks_pod_identity_association.this["accounts/accounts"].role_arn == "arn:aws:iam::000000000000:role/silicon-production-accounts"
    error_message = "An app's pods get the app's role."
  }
  assert {
    condition     = alltrue([for k, a in aws_eks_pod_identity_association.this : endswith(a.role_arn, "role/silicon-practice-accounts") if endswith(k, "/accounts-practice")])
    error_message = "A practice copy gets the practice role and no other."
  }
  assert {
    condition     = length(aws_eks_pod_identity_association.this) == 2 * 4 + 3
    error_message = "Per app: itself, the watching job, and practice in two namespaces. Then three helper programs."
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.helper["external-secrets"].policy, "/silicon/github") && !strcontains(aws_iam_role_policy.helper["external-secrets"].policy, "parameter/silicon/*")
    error_message = "The cluster must not read the keys of our GitHub Apps."
  }
  assert {
    condition     = [for r in output.dns_records_for_own_certificates : "${r.host} ${r.value}" if r.type == "CNAME"] == ["_acme-challenge.quic.stream quic-stream-teamofsilicons-com.certs.teamofsilicons.com"]
    error_message = "One CNAME at Namecheap, once."
  }
  assert {
    condition     = output.argocd_settings["load-balancer-cidrs"] == "[\"10.30.0.0/26\",\"10.30.0.64/26\"]"
    error_message = "The chart gets the load balancer's networks as JSON text."
  }
  assert {
    condition     = output.argocd_settings["package-checker"] == ""
    error_message = "No way to the package checker, unless somebody sets its address."
  }
  assert {
    condition     = jsondecode(output.argocd_settings["platform"]).backSoon == false
    error_message = "\"We'll be back soon\" is off, unless somebody switches it on."
  }
  assert {
    condition     = length(output.valkey) == 0
    error_message = "Ring asks for Valkey, but nothing is ordered from AWS for it."
  }
  assert {
    condition     = output.argocd_settings["registry"] == "000000000000.dkr.ecr.ap-south-1.amazonaws.com"
    error_message = "Address of the image store."
  }
  assert {
    condition     = length(output.for_names.hosts) == 2 && output.for_names.hosts["stream"] == "backend.stream.teamofsilicons.com"
    error_message = "The names folder learns all addresses."
  }
}

run "everything_switched_the_other_way" {
  command   = apply
  state_key = "other"
  module {
    source = "../../terraform/production/2-cluster"
  }
  variables {
    certificate_zone       = null
    spot                   = false
    internal_load_balancer = true
    back_soon_page         = true
    valkey_on_aws          = true
    load_balancer_ready    = true
    database_two_zones     = true
  }
  assert {
    condition     = join(" ", keys(output.valkey)) == "ring"
    error_message = "With valkey_on_aws, Ring gets one."
  }
  assert {
    condition     = [for r in output.dns_records_for_addresses : "${r.host} ${r.value}" if endswith(r.host, ".accounts")] == ["backend.accounts example.ap-south-1.elb.amazonaws.com", "api.accounts example.ap-south-1.elb.amazonaws.com"]
    error_message = "One CNAME per address, to the load balancer."
  }
  assert {
    condition     = length(aws_route53_zone.certificates) == 0 && !contains(keys(aws_iam_role.helper), "cert-manager")
    error_message = "No zone and no role without certificate_zone."
  }
  assert {
    condition     = jsondecode(output.argocd_settings["platform"]).cpuLimits.normal == 8 && jsondecode(output.argocd_settings["platform"]).cpuLimits.spot == 0
    error_message = "Without Spot, normal servers may take everything."
  }
  assert {
    condition     = jsondecode(output.argocd_settings["platform"]).backSoon
    error_message = "The cluster learns that it shows \"We'll be back soon\"."
  }
}

run "servers_without_a_way_out_are_refused" {
  command   = plan
  state_key = "no-way-out"
  module {
    source = "../../terraform/production/2-cluster"
  }
  variables {
    public_addresses = false
  }
  expect_failures = [output.argocd_settings]
}

run "whole_internet_is_refused" {
  command   = plan
  state_key = "internet"
  module {
    source = "../../terraform/production/2-cluster"
  }
  variables {
    admin_networks = ["0.0.0.0/0"]
  }
  expect_failures = [var.admin_networks]
}
