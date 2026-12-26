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

run "refuses_a_host_of_another_app" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/same-host"
  }
  expect_failures = [output.apps]
}

run "refuses_more_names_than_a_certificate_takes" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./broken/too-many-hosts"
  }
  expect_failures = [output.apps]
}

run "accepts_the_22_apps" {
  command = plan
  module {
    source = "../../terraform/modules/needs"
  }
  variables {
    apps_dir = "./apps"
  }
  assert {
    condition     = length(output.apps) == 22 && length(output.repositories) == 23 && contains(output.repositories, "silicon/calc-renderer")
    error_message = "22 apps, and one more image store for Calc's own worker image."
  }
  assert {
    condition     = join(" ", output.apps["hook"].database_users) == "hook_api hook_worker hook_migrator" && join(" ", output.apps["briefcase"].database_users) == "briefcase_api briefcase_owner"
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
