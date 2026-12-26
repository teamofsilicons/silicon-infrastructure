# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.
# Everything else has a default in variables.tf.

account_id     = "000000000000"
state_bucket   = "example-terraform-state"
admins         = ["arn:aws:iam::000000000000:role/example-admin"]
admin_networks = ["203.0.113.7/32"]
alarm_emails   = ["alarms@example.com"]
