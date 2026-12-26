# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.

account_id   = "000000000000"
state_bucket = "example-terraform-state"

# Teams that AWS trusts already. Look in IAM under "Identity providers".
known_teams = ["example-old-team"]

websites = {
  calc  = { team = "example-team", project = "silicon-calc" }
  write = { team = "example-old-team", project = "silicon-write-web" }
}
