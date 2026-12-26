# The switch for the practice: names that only work inside our network.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.terraform_remote_state.cluster
  values = {
    outputs = {
      for_names = {
        region        = "ap-south-1"
        vpc_id        = "vpc-00000000000000000"
        load_balancer = "silicon-production-internal"
        hosts         = { accounts = "backend.accounts.teamofsilicons.com", ting = "backend.ting.teamofsilicons.com" }
      }
    }
  }
}

run "names" {
  command = apply
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
  }
  assert {
    condition     = length(aws_route53_zone.backend) == 2 && aws_route53_zone.backend["accounts"].name == "backend.accounts.teamofsilicons.com"
    error_message = "One small zone per backend, never one for the whole domain."
  }
}

run "only_some_names" {
  command = apply
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    only         = ["ting"]
  }
  assert {
    condition     = keys(aws_route53_zone.backend) == ["ting"] && keys(aws_route53_record.backend) == ["ting"]
    error_message = "In a move in waves, an open app gets its public address back, and the others stay inside."
  }
}

run "refuses_an_unknown_app" {
  command = plan
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    only         = ["tingg"]
  }
  expect_failures = [var.only]
}
