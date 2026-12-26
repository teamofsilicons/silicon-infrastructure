# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.

account_id      = "000000000000"
region          = "us-east-1"
subnet_id       = "subnet-00000000000000000"
firewall_groups = ["sg-00000000000000000"]
secret_arns     = ["arn:aws:secretsmanager:us-east-1:000000000000:secret:example-AbCdEf"]
bucket          = "example-backups"
folder          = "move/databases"
