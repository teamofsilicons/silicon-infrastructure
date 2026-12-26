# Wrong needs.yaml files. Each one has to stop Terraform.

run "refuses_wrong_name" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/wrong-name"
  }
  expect_failures = [output.apps]
}

run "refuses_unknown_line" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/unknown-line"
  }
  expect_failures = [output.apps]
}

run "refuses_star_right" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/star-right"
  }
  expect_failures = [output.apps]
}

run "refuses_role_right" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/role-right"
  }
  expect_failures = [output.apps]
}

run "refuses_same_database_user" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/same-database-user"
  }
  expect_failures = [output.apps]
}

run "refuses_same_image" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/same-image"
  }
  expect_failures = [output.apps]
}

run "accepts_the_23_apps" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./apps"
  }
  assert {
    condition     = length(output.apps) == 23 && length(output.repositories) == 24 && contains(output.repositories, "silicon/calc-renderer")
    error_message = "23 apps, and one more image store for Calc's own worker image."
  }
  assert {
    condition     = output.apps["hook"].database_users == tolist(["hook_api", "hook_worker", "hook_migrator"]) && output.apps["briefcase"].database_users == tolist(["briefcase_api", "briefcase_owner"])
    error_message = "A short name gets the app's name in front. A name with _ stays."
  }
}

# The real files. They must be right as well.
run "accepts_the_real_apps" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "../../apps"
  }
}
