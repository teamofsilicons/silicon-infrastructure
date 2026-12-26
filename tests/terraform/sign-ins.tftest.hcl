# The tables where our websites at Vercel remember who is signed in.

mock_provider "aws" {
  source = "./mocks"
}

override_data {
  target = data.terraform_remote_state.base
  values = {
    outputs = { for_cluster = { name = "silicon-production", region = "ap-south-1" } }
  }
}

variables {
  state_bucket = "example-terraform-state"
}

run "off_without_websites" {
  command = plan
  module {
    source = "../../terraform/production/6-sign-ins"
  }
  assert {
    condition     = length(aws_dynamodb_table.sign_ins) == 0 && length(aws_iam_role.website) == 0 && length(aws_iam_openid_connect_provider.vercel) == 0
    error_message = "Nothing may be made before somebody names a website."
  }
}

run "all_thirteen" {
  command = apply
  module {
    source = "../../terraform/production/6-sign-ins"
  }
  variables {
    known_teams = ["old-team"]
    websites = merge(
      { for app in ["briefcase", "calc", "developers", "organizations", "present", "remind", "waveform"] : app => { team = "new-team", project = "silicon-${app}" } },
      { for app in ["commit", "connect", "dm", "extend", "hook", "write"] : app => { team = "old-team", project = "silicon-${app}-web" } },
    )
  }
  assert {
    condition     = length(aws_dynamodb_table.sign_ins) == 13 && length(aws_iam_role.website) == 13
    error_message = "One table and one role per website."
  }
  assert {
    condition     = join(" ", keys(aws_iam_openid_connect_provider.vercel)) == "new-team" && join(" ", keys(data.aws_iam_openid_connect_provider.vercel)) == "old-team"
    error_message = "A team that AWS trusts already may not be made again."
  }
  assert {
    condition = jsondecode(aws_iam_role.website["write"].assume_role_policy).Statement[0].Condition == {
      StringEquals = {
        "oidc.vercel.com/old-team:aud" = "https://vercel.com/old-team"
        "oidc.vercel.com/old-team:sub" = "owner:old-team:project:silicon-write-web:environment:production"
      }
    }
    error_message = "Only the live version of the website's own project may use the role."
  }
  assert {
    condition = alltrue([for app, p in aws_iam_role_policy.website : length(jsondecode(p.policy).Statement) == 1
      && jsondecode(p.policy).Statement[0].Action == ["dynamodb:GetItem", "dynamodb:PutItem"]
    && jsondecode(p.policy).Statement[0].Resource == [aws_dynamodb_table.sign_ins[app].arn]])
    error_message = "Read one row and write one row, only in the own table."
  }
  assert {
    condition     = alltrue([for t in aws_dynamodb_table.sign_ins : t.hash_key == "pk" && one(t.ttl).attribute_name == "expires" && t.deletion_protection_enabled])
    error_message = "The websites' code expects the key `pk` and the time `expires`."
  }
  assert {
    condition     = output.vercel_settings["calc"].REFRESH_STATE_TABLE == "silicon-production-calc-sign-ins" && output.vercel_settings["calc"].REFRESH_STATE_REGION == "ap-south-1" && length(output.vercel_settings) == 13
    error_message = "Vercel needs the three settings for each website."
  }
}

run "refuses_a_website_without_sign_ins" {
  command = plan
  module {
    source = "../../terraform/production/6-sign-ins"
  }
  variables {
    websites = { ring = { team = "new-team", project = "silicon-ring" } }
  }
  expect_failures = [var.websites]
}

run "refuses_a_star" {
  command = plan
  module {
    source = "../../terraform/production/6-sign-ins"
  }
  variables {
    websites = { calc = { team = "new-team", project = "*" } }
  }
  expect_failures = [var.websites]
}

run "refuses_two_websites_in_one_project" {
  command = plan
  module {
    source = "../../terraform/production/6-sign-ins"
  }
  variables {
    websites = { calc = { team = "new-team", project = "same" }, write = { team = "new-team", project = "same" } }
  }
  expect_failures = [var.websites]
}
