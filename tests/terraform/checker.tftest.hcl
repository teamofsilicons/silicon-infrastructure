# The private way to Apps' package checker in another region.

mock_provider "aws" {
  source = "./mocks"
}

mock_provider "aws" {
  alias  = "other"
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

variables {
  state_bucket = "example-terraform-state"
  other_region = "us-east-1"
  other_vpc_id = "vpc-00000000000000001"
  other_cidr   = "192.0.2.0/24"
}

run "way_to_the_checker" {
  command = apply
  module {
    source = "../../terraform/production/4-checker"
  }
  assert {
    condition     = aws_route.there.destination_cidr_block == "192.0.2.0/24" && aws_vpc_peering_connection.checker.peer_region == "us-east-1"
    error_message = "Only the other network's addresses go through the connection."
  }
  assert {
    condition     = length(output.by_hand) == 3
    error_message = "The steps in the other region must be listed."
  }
}

run "refuses_the_same_addresses" {
  command = plan
  module {
    source = "../../terraform/production/4-checker"
  }
  variables {
    other_cidr = "10.30.0.0/16"
  }
  expect_failures = [aws_vpc_peering_connection.checker]
}
