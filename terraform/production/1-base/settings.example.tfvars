# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.
# Everything else has a default in variables.tf.

account_id         = "000000000000"
bucket_prefix      = "example"
monthly_budget_usd = 1000
budget_emails      = ["alarms@example.com"]

# One line per app. This shows which form a repo uses:  gh api repos/OWNER/REPO/actions/oidc/customization/sub
github_subjects = {
  hook = "repo:example/silicon-hook:ref:refs/heads/main"
  calc = "repo:example@1/silicon-calc@2:ref:refs/heads/main"
}
github_infrastructure_subject = "repo:example@1/silicon-infrastructure@3:ref:refs/heads/main"

# Recommended as soon as the shared workflow exists. Then no other workflow on main can use a build role:
# github_build_workflows = ["example/workflows/.github/workflows/deploy.yml@refs/heads/main"]

# Files that are in S3 already stay where they are:
# existing_buckets = {
#   briefcase = { files = { bucket = "example-bucket-of-today" } }
# }

# What an AWS right from needs.yaml is for:
# aws_resources = {
#   ring = { "lambda:InvokeFunction" = ["arn:aws:lambda:us-east-1:000000000000:function:example"] }
# }
