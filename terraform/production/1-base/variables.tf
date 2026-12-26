# ---- must be set in settings.auto.tfvars ----

variable "bucket_prefix" {
  description = "First part of every bucket's name. Bucket names are unique in all of AWS, so take something of our own"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,18}[a-z0-9]$", var.bucket_prefix))
    error_message = "3 to 20 lower case letters, digits and -."
  }
}

variable "monthly_budget_usd" {
  description = "For everything tagged project = silicon-pods, before credits. Mails at 50, 80 and 100%, and when AWS expects 100%. Nothing is switched off"
  type        = number
  default     = 350
}

variable "budget_emails" {
  type = set(string)
  validation {
    condition     = length(var.budget_emails) > 0 && length(var.budget_emails) <= 10
    error_message = "One to ten addresses."
  }
}

# ---- have a good default ----

variable "github_subjects" {
  description = <<-EOT
    App => how GitHub names the main branch of its repo, exactly, without a star.
    Repo made before 15 July 2026:            repo:OWNER/REPO:ref:refs/heads/main
    Made, renamed or moved after that day:    repo:OWNER@OWNER_ID/REPO@REPO_ID:ref:refs/heads/main
    An app without a line here gets no build role yet.
  EOT
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for s in values(var.github_subjects) : can(regex("^repo:[A-Za-z0-9_.-]+(@[0-9]+)?/[A-Za-z0-9_.-]+(@[0-9]+)?:ref:refs/heads/main$", s))])
    error_message = "Write the exact subject of the main branch, without * or ?."
  }
}

variable "github_infrastructure_subject" {
  description = "The same for the main branch of this repository. Null: no silicon-record-release role yet"
  type        = string
  default     = null
  validation {
    condition     = var.github_infrastructure_subject == null || can(regex("^repo:[A-Za-z0-9_.-]+(@[0-9]+)?/[A-Za-z0-9_.-]+(@[0-9]+)?:ref:refs/heads/main$", var.github_infrastructure_subject))
    error_message = "Write the exact subject of the main branch, without * or ?."
  }
}

variable "github_build_workflows" {
  description = "Only these shared workflows get a build role, for example [\"OWNER/REPO/.github/workflows/deploy.yml@refs/heads/main\"]. Empty: any workflow on main"
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for w in var.github_build_workflows : !strcontains(w, "*") && !strcontains(w, "?")])
    error_message = "Exact names only, without * or ?."
  }
}

variable "create_github_provider" {
  description = "false when this AWS account already has an entry for token.actions.githubusercontent.com. It can only have one"
  type        = bool
  default     = true
}

variable "existing_buckets" {
  description = "App => bucket name in needs.yaml => the bucket that is there already. Terraform only gives access to it"
  type        = map(map(object({ bucket = string, kms_key_arn = optional(string) })))
  default     = {}
}

variable "aws_resources" {
  description = "App => AWS right from needs.yaml => what it is for (ARNs). Not for s3 rights: those are always for the app's own buckets"
  type        = map(map(list(string)))
  default     = {}
}

variable "browser_origins" {
  description = "App => websites that upload and download directly. Left out: the app's own website"
  type        = map(list(string))
  default     = {}
}

variable "practice" {
  description = "Roles and buckets for the practice copy of the data"
  type        = bool
  default     = true
}

variable "old_versions_days" {
  description = "How long a replaced or deleted file can be brought back. This is for our mistakes, not a recycle bin for people"
  type        = number
  default     = 30
}

variable "old_versions_days_of" {
  description = "App => another number of days than old_versions_days"
  type        = map(number)
  default     = {}
}

variable "delete_after_days" {
  description = "App => bucket name in needs.yaml => files are deleted after so many days. Old versions go just as fast. Extend only keeps a file until it is in Briefcase"
  type        = map(map(number))
  default     = { extend = { uploads = 1 } }
}

variable "keep_images" {
  description = "How many images of each program stay. Never removed by age"
  type        = number
  default     = 20
}

variable "wait_for_certificates" {
  description = "Set to true after the DNS records are added, to see that AWS accepts them"
  type        = bool
  default     = false
}

variable "network_cidr" {
  description = "A /16 that no other network of ours uses"
  type        = string
  default     = "10.30.0.0/16"
}

variable "domain" {
  type    = string
  default = "teamofsilicons.com"
}

variable "skip_apps" {
  type    = set(string)
  default = ["sample"]
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "account_id" {
  description = "Our AWS account number. When set, Terraform refuses to run in any other account"
  type        = string
  default     = null
}

variable "apps_dir" {
  description = "Only for tests. Left out: the folder apps/ of this repo"
  type        = string
  default     = null
}
