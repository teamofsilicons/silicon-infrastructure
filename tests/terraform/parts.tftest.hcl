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
    repositories     = ["silicon/calc", "silicon/calc-renderer"]
    keep_unused_days = 180
  }
  assert {
    condition     = alltrue([for r in aws_ecr_repository.this : r.image_tag_mutability == "IMMUTABLE" && r.image_scanning_configuration[0].scan_on_push])
    error_message = "Tags can't change, and every image is scanned."
  }
  assert {
    condition     = alltrue([for p in aws_ecr_lifecycle_policy.this : alltrue([for r in jsondecode(p.policy).rules : r.selection.countType == "sinceImagePulled" && r.selection.countNumber >= 60])])
    error_message = "Clean up only by when an image was last fetched, never by count or age."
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
    condition     = [for s in jsondecode(aws_iam_role_policy.record_release[0].policy).Statement : "${join(",", s.Action)} ${join(",", s.Resource)}"] == ["ecr:DescribeImages arn:aws:ecr:ap-south-1:000000000000:repository/silicon/*", "ssm:GetParameter arn:aws:ssm:ap-south-1:000000000000:parameter/silicon/github/recorder-app"]
    error_message = "The infrastructure repo may only look at images and read its own key."
  }
}

run "certificates" {
  command = apply
  module {
    source = "../../terraform/modules/certificates"
  }
  variables {
    names = ["backend.hook.teamofsilicons.com"]
    wait  = false
  }
  assert {
    condition     = output.records["backend.hook.teamofsilicons.com"].name == "_0123.example.teamofsilicons.com"
    error_message = "Namecheap wants names without the dot at the end."
  }
}
