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

run "an_open_app_leads_to_the_public_load_balancer" {
  command = apply
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    open         = ["accounts"]
  }
  override_data {
    target = data.aws_lb.internal
    values = { dns_name = "internal.example.com", zone_id = "ZINTERNAL" }
  }
  override_data {
    target = data.aws_lb.public
    values = { dns_name = "public.example.com", zone_id = "ZPUBLIC" }
  }
  assert {
    condition     = data.aws_lb.public[0].name == "silicon-production"
    error_message = "The public load balancer has the cluster's name."
  }
  assert {
    condition = (one(aws_route53_record.backend["accounts"].alias).name == "public.example.com" && one(aws_route53_record.backend["accounts"].alias).zone_id == "ZPUBLIC"
    && one(aws_route53_record.backend["ting"].alias).name == "internal.example.com" && length(aws_route53_zone.backend) == 2)
    error_message = "Only the open app's name changes, and no name goes away."
  }
}

run "the_internal_load_balancer_can_go_when_all_are_open" {
  command = apply
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    open         = ["accounts", "ting"]
  }
  override_data {
    target = data.aws_lb.public
    values = { dns_name = "public.example.com", zone_id = "ZPUBLIC" }
  }
  assert {
    condition     = length(data.aws_lb.internal) == 0
    error_message = "Nobody may ask for the internal load balancer any more, or every plan fails once it is gone."
  }
  assert {
    condition     = alltrue([for r in aws_route53_record.backend : one(r.alias).name == "public.example.com"]) && length(aws_route53_record.backend) == 2
    error_message = "All names stay and lead to the public load balancer."
  }
}

run "refuses_to_open_an_unknown_app" {
  command = plan
  module {
    source = "../../terraform/production/3-names"
  }
  variables {
    state_bucket = "example-terraform-state"
    open         = ["tingg"]
  }
  expect_failures = [var.open]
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
