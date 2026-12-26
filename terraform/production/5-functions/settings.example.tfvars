# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.

account_id   = "000000000000"
state_bucket = "example-terraform-state"

# Keep the zips: each plan reads them.
zips = {
  briefcase = "/path/to/render.zip"
  browser   = "/path/to/recordings.zip"
}
