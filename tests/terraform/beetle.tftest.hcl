# The server on which users' AIs run programs.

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
        server_subnet_ids = ["subnet-00000000000000001", "subnet-00000000000000002", "subnet-00000000000000003"]
      }
    }
  }
}
override_data {
  target = data.aws_subnets.near_the_database
  values = { ids = ["subnet-00000000000000002"] }
}

variables {
  state_bucket = "example-terraform-state"
  image        = "ami-00000000000000001"
  disk_gb      = 100
}

run "at_first_nothing_gets_out" {
  command = plan
  module {
    source = "../../terraform/production/10-beetle"
  }
  assert {
    condition     = length(aws_vpc_security_group_egress_rule.internet) == 0 && length(aws_vpc_security_group_ingress_rule.ssh) == 0
    error_message = "The image starts everything by itself: until somebody opens the way, nothing gets out. And nobody has SSH who isn't named."
  }
  assert {
    condition     = yamldecode(aws_instance.server.user_data).bootcmd[1] == "printf '[Unit]\\nConditionPathExists=/etc/beetle-may-start\\n' > /etc/systemd/system/beetle.service.d/hold.conf"
    error_message = "Beetle doesn't start by itself: it waits for a file that only a person makes."
  }
}

run "beetle" {
  command = apply
  module {
    source = "../../terraform/production/10-beetle"
  }
  variables {
    way_out  = true
    ssh_from = ["192.0.2.7/32"]
    type     = "m6a.large"
  }
  assert {
    condition     = [for r in aws_vpc_security_group_ingress_rule.ssh : [r.cidr_ipv4, r.from_port, r.to_port]] == [["192.0.2.7/32", 22, 22]]
    error_message = "SSH only from the named address."
  }
  assert {
    condition     = length(aws_instance.server.credit_specification) == 0 || !startswith(aws_instance.server.instance_type, "m")
    error_message = "Only t types know saved processor time."
  }

  assert {
    condition     = { for k, r in aws_vpc_security_group_ingress_rule.web : k => [r.from_port, r.to_port, r.ip_protocol] } == { http = [80, 80, "tcp"], https = [443, 443, "tcp"] }
    error_message = "Only the web gets in from everywhere."
  }
  assert { # the first and the last number of each range
    condition = alltrue([
      for c in [for r in aws_vpc_security_group_egress_rule.internet : [for n in [0, -1] : sum([for i, o in split(".", cidrhost(r.cidr_ipv4, n)) : tonumber(o) * pow(256, 3 - i)])]] :
      c[1] < 10 * pow(256, 3) || c[0] >= 11 * pow(256, 3)
    ])
    error_message = "Nothing in 10.0.0.0/8 is allowed: not the database, not a pod, not another server."
  }
  assert {
    condition     = sum([for r in aws_vpc_security_group_egress_rule.internet : pow(2, 32 - tonumber(split("/", r.cidr_ipv4)[1]))]) == pow(2, 32) - pow(2, 24)
    error_message = "Everything else is allowed: the ranges together are the whole internet without 10.0.0.0/8."
  }
  assert {
    condition     = !contains(keys(aws_security_group.server.tags), "silicon/servers")
    error_message = "With this tag the cluster would give this firewall to its own servers."
  }
  assert {
    condition     = aws_iam_role_policy_attachment.session_manager.policy_arn == "arn:aws:iam::aws:policy/AmazonSSMManagedEC2InstanceDefaultPolicy"
    error_message = "AWS's other policy for Session Manager may read every secret."
  }
  assert {
    condition     = aws_instance.server.instance_market_options == null || length(aws_instance.server.instance_market_options) == 0
    error_message = "Never a server that AWS may take back: the CTO's rule for every project."
  }
  assert {
    condition     = aws_instance.server.disable_api_termination && !aws_instance.server.root_block_device[0].delete_on_termination && aws_instance.server.root_block_device[0].encrypted
    error_message = "People's data: nobody deletes the server by mistake, and the disk outlives it."
  }
  assert {
    condition     = aws_instance.server.metadata_options[0].http_tokens == "required" && aws_instance.server.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "A program behind one of Beetle's walls doesn't get the server's role."
  }
  assert {
    condition     = aws_dlm_lifecycle_policy.copies[0].policy_details[0].target_tags == tomap({ Name = "silicon-production-beetle" }) && aws_dlm_lifecycle_policy.copies[0].policy_details[0].schedule[0].retain_rule[0].count == 7
    error_message = "A copy each night, only of its own disk, seven are kept."
  }
}

run "refuses_arm" {
  command = plan
  module {
    source = "../../terraform/production/10-beetle"
  }
  variables {
    type = "t4g.large"
  }
  expect_failures = [var.type]
}

run "refuses_ssh_from_everywhere" {
  command = plan
  module {
    source = "../../terraform/production/10-beetle"
  }
  variables {
    ssh_from = ["0.0.0.0/0"]
  }
  expect_failures = [var.ssh_from]
}
