# ---- must be set in settings.auto.tfvars ----

variable "state_bucket" {
  description = "The bucket from ../../state.tfvars"
  type        = string
}

variable "admins" {
  description = "AWS roles or users (ARN) that may do everything in the cluster. For a role from a single sign-in, take the role, not the session"
  type        = list(string)
  validation {
    condition     = length(var.admins) > 0 && alltrue([for a in var.admins : can(regex("^arn:[a-z-]+:iam::[0-9]{12}:(role|user)/", a))])
    error_message = "At least one, each as arn:aws:iam::ACCOUNT:role/NAME or user/NAME."
  }
}

variable "alarm_emails" {
  type = set(string)
}

# ---- have a good default ----

variable "admin_networks" {
  description = "From where people reach the cluster's control address, for example [\"203.0.113.7/32\"]. They still have to sign in. Empty: nobody from outside, then Argo CD can only be set up from inside"
  type        = list(string)
  default     = []
  validation {
    condition     = !contains(var.admin_networks, "0.0.0.0/0")
    error_message = "Not the whole internet. Name your own network, for example 203.0.113.7/32."
  }
}

variable "kubernetes_version" {
  description = "AWS supports 1.37 until 1 December 2027 at the normal price. Updates go one step at a time and never back"
  type        = string
  default     = "1.37"
}

variable "postgres_version" {
  type    = string
  default = "18"
}

variable "database_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "database_storage_gb" {
  description = "It grows by itself from `start` up to `most`. It never gets smaller again"
  type        = object({ start = number, most = number })
  default     = { start = 30, most = 100 }
}

variable "database_two_zones" {
  description = "true: a second database server in the other zone takes over by itself. Doubles the database's price"
  type        = bool
  default     = false
}

variable "database_backup_days" {
  description = "How far back the database can be brought back, to any minute"
  type        = number
  default     = 7
}

variable "database_max_connections" {
  description = "About what 4 GB of memory carry. Change it together with database_class. A change needs a restart of the database"
  type        = number
  default     = 400
}

variable "valkey_on_aws" {
  description = "true: each app with `valkey: true` gets a small Valkey server from AWS (ElastiCache). false: it runs as a normal pod in the cluster, which costs nothing extra"
  type        = bool
  default     = false
}

variable "valkey_node_type" {
  type    = string
  default = "cache.t4g.micro"
}

variable "log_days" {
  type    = number
  default = 14
}

variable "certificate_zone" {
  description = "For Stream's direct entrance (UDP): its pod needs the certificate itself, and renews it with proofs in this small zone. Null: off"
  type        = string
  default     = "certs.teamofsilicons.com"
}

# The next three are for platform/, which makes the servers and load balancers. It gets them through Argo CD (outputs.tf).

variable "spot" {
  description = "true: next to one normal server we use spare servers of AWS, which cost less and can go away with two minutes' notice. false: only normal servers"
  type        = bool
  default     = true
}

variable "public_addresses" {
  description = "Servers call out through their own public address. Nothing comes in that way. false needs a NAT gateway, about 36 dollars more a month"
  type        = bool
  default     = true
}

variable "internal_load_balancer" {
  description = "Only for the practice before a move, about a dollar a day. See ../3-names"
  type        = bool
  default     = false
}

variable "back_soon_page" {
  description = "For the hours of a move: the load balancer shows \"We'll be back soon\" for every address that no app has. Our page addresses also need page_certificate in ../1-base"
  type        = bool
  default     = false
}

variable "package_checker_address" {
  description = "The private address of the server that checks Linux packages for Apps, after ../4-checker. Empty: Apps' pods have no way there, and nobody can upload a Linux package"
  type        = string
  default     = ""
  validation {
    condition     = var.package_checker_address == "" || can(cidrhost("${var.package_checker_address}/32", 0))
    error_message = "One plain address, without a port."
  }
}

variable "load_balancer_ready" {
  description = "Set to true after the first app has started and the cluster has made the load balancer. Adds two alarms about errors, and lists the DNS records of the addresses"
  type        = bool
  default     = false
}

variable "state_region" {
  type    = string
  default = "ap-south-1"
}

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}
