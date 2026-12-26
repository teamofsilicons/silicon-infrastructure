# The server that checks strangers' packages, in a network of its own.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.terraform_remote_state.base
  values = {
    outputs = {
      for_cluster = {
        name              = "silicon-production"
        region            = "ap-south-1"
        vpc_id            = "vpc-00000000000000000"
        network_cidr      = "10.30.0.0/16"
        server_subnet_ids = ["subnet-00000000000000001", "subnet-00000000000000002"]
      }
    }
  }
}
override_data {
  target = data.aws_eks_cluster.this
  values = { vpc_config = [{ cluster_security_group_id = "sg-00000000000000007" }] }
}
override_data {
  target = data.aws_subnet.servers["subnet-00000000000000001"]
  values = { cidr_block = "10.30.32.0/19", availability_zone = "ap-south-1a" }
}
override_data {
  target = data.aws_subnet.servers["subnet-00000000000000002"]
  values = { cidr_block = "10.30.64.0/19", availability_zone = "ap-south-1b" }
}

variables {
  state_bucket = "example-terraform-state"
}

run "locked_away" {
  command = apply
  module {
    source = "../../terraform/production/9-checker"
  }

  assert {
    condition = (aws_vpc_security_group_ingress_rule.apps.referenced_security_group_id == "sg-00000000000000007" && aws_vpc_security_group_ingress_rule.apps.cidr_ipv4 == null
    && aws_vpc_security_group_ingress_rule.apps.from_port == 4312 && aws_vpc_security_group_ingress_rule.apps.to_port == 4312)
    error_message = "Only the cluster's normal servers get in, only on 4312."
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.https.from_port == 443 && aws_vpc_security_group_egress_rule.https.to_port == 443
    error_message = "Only HTTPS gets out."
  }
  assert {
    condition     = toset([for r in aws_route.back_to_the_servers : r.destination_cidr_block]) == toset(["10.30.32.0/19", "10.30.64.0/19"])
    error_message = "Its line leads to the servers only, not to the databases."
  }
  assert {
    condition     = aws_route.to_the_checker.destination_cidr_block == "10.40.0.10/32" && aws_instance.this.private_ip == "10.40.0.10" && output.address == "10.40.0.10"
    error_message = "From the cluster one address can be reached, no other."
  }
  assert {
    condition = (toset([for r in aws_network_acl.this.ingress : "${r.rule_no} ${r.action} ${r.cidr_block} ${r.from_port}-${r.to_port}"])
      == toset(["100 allow 10.30.32.0/19 4312-4312", "101 allow 10.30.64.0/19 4312-4312", "200 deny 10.0.0.0/8 0-0", "300 allow 0.0.0.0/0 32768-60999"])
      && toset([for r in aws_network_acl.this.egress : "${r.rule_no} ${r.action} ${r.cidr_block} ${r.from_port}-${r.to_port}"])
    == toset(["100 allow 10.30.32.0/19 1024-65535", "101 allow 10.30.64.0/19 1024-65535", "200 deny 10.0.0.0/8 0-0", "300 allow 0.0.0.0/0 443-443"]))
    error_message = "The second lock: Apps in on 4312, answers (pods call from any port since 1024), HTTPS out but not into our own networks."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : [s.Effect, s.Action, s.Resource]] == [
      ["Allow", ["ssm:GetParameter"], ["arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/production/apps/APPS_RUNNER_TOKEN"]]
    ]
    error_message = "It reads one secret."
  }
  assert {
    condition     = aws_iam_role_policy_attachment.session_manager.policy_arn == "arn:aws:iam::aws:policy/AmazonSSMManagedEC2InstanceDefaultPolicy"
    error_message = "AWS's other policy for Session Manager may read every secret."
  }
  assert {
    condition     = aws_instance.this.instance_market_options == null || length(aws_instance.this.instance_market_options) == 0
    error_message = "Never a server that AWS may take back: the CTO's rule for every project."
  }
  assert {
    condition = (aws_instance.this.metadata_options[0].http_tokens == "required" && aws_instance.this.metadata_options[0].http_put_response_hop_limit == 1
    && aws_instance.this.root_block_device[0].encrypted && aws_instance.this.credit_specification[0].cpu_credits == "standard")
    error_message = "A program in a container doesn't get its role, the disk is encrypted, the price stays the same."
  }
}

run "refuses_our_own_addresses" {
  command = plan
  module {
    source = "../../terraform/production/9-checker"
  }
  variables {
    cidr = "10.30.200.0/26"
  }
  expect_failures = [aws_vpc.this]
}
