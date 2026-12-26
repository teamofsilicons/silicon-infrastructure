# The small server beside the cluster.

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
        server_subnet_ids = ["subnet-00000000000000001", "subnet-00000000000000002", "subnet-00000000000000003"]
      }
    }
  }
}
override_data {
  target = data.aws_security_group.database
  values = { id = "sg-00000000000000009" }
}
override_data {
  target = data.aws_subnets.near_the_database
  values = { ids = ["subnet-00000000000000002"] }
}

variables {
  state_bucket = "example-terraform-state"
}

run "small_server" {
  command = apply
  module {
    source = "../../terraform/production/8-small-server"
  }

  assert {
    condition     = { for k, r in aws_vpc_security_group_ingress_rule.web : k => [r.from_port, r.to_port, r.ip_protocol, r.security_group_id == aws_security_group.server.id] } == { http = [80, 80, "tcp", true], https = [443, 443, "tcp", true] }
    error_message = "Only the web gets in: no SSH."
  }
  assert {
    condition = (aws_vpc_security_group_ingress_rule.database.security_group_id == "sg-00000000000000009" && aws_vpc_security_group_ingress_rule.database.referenced_security_group_id == aws_security_group.server.id
    && aws_vpc_security_group_ingress_rule.database.from_port == 5432 && aws_vpc_security_group_ingress_rule.database.to_port == 5432)
    error_message = "The database lets in this server's firewall, only on 5432."
  }
  assert {
    condition     = !contains(keys(aws_security_group.server.tags), "silicon/servers")
    error_message = "With this tag the cluster would give this firewall to its own servers."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.server.policy).Statement : [s.Effect, s.Action, s.Resource]] == [
      ["Allow", ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"], ["arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/small-server/*"]]
    ]
    error_message = "It reads its own secrets, and none of the apps in the cluster."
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
    condition     = aws_instance.server.disable_api_termination && aws_instance.server.credit_specification[0].cpu_credits == "standard" && aws_instance.server.subnet_id == "subnet-00000000000000002"
    error_message = "Nobody deletes it by mistake, it costs the same every month, and it is near the database."
  }
  assert {
    condition     = aws_instance.server.root_block_device[0].encrypted && aws_instance.server.metadata_options[0].http_tokens == "required" && aws_instance.server.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "Its disk is encrypted, and a program in a container doesn't get its role."
  }
  assert {
    condition     = aws_eip.server.instance == aws_instance.server.id
    error_message = "It keeps its address."
  }
}

run "while_an_app_moves_in" {
  command = plan
  module {
    source = "../../terraform/production/8-small-server"
  }
  variables {
    may_store      = ["one/SETTINGS", "two/SETTINGS"]
    more_processor = true
  }
  assert {
    condition     = aws_instance.server.credit_specification[0].cpu_credits == "unlimited"
    error_message = "Fast while an app moves in."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.server.policy).Statement : s.Resource if s.Action == ["ssm:PutParameter"]] == [
      ["arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/small-server/one/SETTINGS", "arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/small-server/two/SETTINGS"]
    ]
    error_message = "It writes exactly the named secrets."
  }
}

run "refuses_to_store_everything" {
  command = plan
  module {
    source = "../../terraform/production/8-small-server"
  }
  variables {
    may_store = ["one/*"]
  }
  expect_failures = [var.may_store]
}
