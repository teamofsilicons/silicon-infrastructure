# Copy to settings.auto.tfvars (Git ignores that one) and put in the real values.

account_id      = "000000000000"
region          = "us-east-1"
subnet_id       = "subnet-00000000000000000"
firewall_groups = ["sg-00000000000000000"]
secret_arns     = ["arn:aws:secretsmanager:us-east-1:000000000000:secret:example-AbCdEf"]
bucket          = "example-backups"
folder          = "move/databases"

# Only when a restored copy of a database is needed:
# restored = { snapshot = "example-snapshot", type = "db.t4g.small", subnet_group = "example", firewall_group = "sg-00000000000000000" }
