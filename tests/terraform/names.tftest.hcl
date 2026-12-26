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
        called        = ["accounts"]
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
    condition     = length(aws_route53_zone.backend) == 1 && aws_route53_zone.backend["accounts"].name == "backend.accounts.teamofsilicons.com"
    error_message = "One small zone per called backend, never one for the whole domain."
  }
}

run "named_in_the_settings" {
  command   = apply
  state_key = "settings"
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    backends     = ["ting"]
  }
  assert {
    condition     = join(" ", keys(output.names)) == "ting"
    error_message = "The settings can name the backends."
  }
}
