# ---- must be set in settings.auto.tfvars ----

variable "bucket_prefix" {
  description = "First part of every bucket's name. Bucket names are unique in all of AWS, so take something of our own"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,18}[a-z0-9]$", var.bucket_prefix))
    error_message = "3 to 20 lower case letters, digits and -."
  }
}

variable "budget_first_mail_usd" {
  description = "First mail when everything in our region has cost this much in a month, before credits. Nothing is switched off"
  type        = number
  default     = 350
}

variable "budget_limit_usd" {
  description = "Second mail at this cost, and one as soon as AWS expects that the month will cost more"
  type        = number
  default     = 500
  validation {
    condition     = var.budget_limit_usd > var.budget_first_mail_usd
    error_message = "Has to be more than budget_first_mail_usd."
  }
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
  description = "Not used today: all our buckets are new. App => bucket name in needs.yaml => a bucket that is there already. Terraform only gives access to it"
  type        = map(map(object({ bucket = string, kms_key_arn = optional(string) })))
  default     = {}
}

variable "aws_resources" {
  description = "App => AWS right from needs.yaml => what it is for (ARNs). Without a line here the app does not get that right, and Terraform warns. Not for s3 rights: those are always for the app's own buckets"
  type        = map(map(list(string)))
  default     = {}
}

variable "browser_origins" {
  description = "App => websites that upload and download directly. Left out: the app's own website"
  type        = map(list(string))
  # Briefcase is used from other pages too: DM sends large files straight to its bucket, and after a redirect a browser names no website at all ("null").
  # The bucket stays private. What lets somebody in is the signed link, which is valid for a short time, not the page's address. It is the same today.
  default = { briefcase = ["*"] }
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
  description = "App => another number of days than old_versions_days, where people were told that files are really gone by a certain day"
  type        = map(number)
  default     = { browser = 1, extend = 1 }
}

# S3 counts whole days and rounds up to the next midnight, for the file and again for its old version. So a file is really gone at
# the latest after: days here + old versions + 2. Browser promises 180 days for recordings: 177 + 1 + 2.
variable "delete_after_days" {
  description = "App => bucket name in needs.yaml => beginning of the file names => days after which those files are deleted. \"\" means all files"
  type        = map(map(map(number)))
  default = {
    browser = { recordings = { "recordings/ready/" = 2, "recordings/archive/" = 177 } }
    extend  = { uploads = { "" = 1 } } # only there until they are in Briefcase
  }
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

variable "page_certificate" {
  description = "One more certificate, for every name right below our domain (*.DOMAIN). Only for the page \"We'll be back soon\" during a move, see back_soon_page in ../2-cluster"
  type        = bool
  default     = false
}

variable "old_names" {
  description = "Old names that no app has as its own any more. Each gets a certificate of its own, so that no app's certificate is replaced. What they answer: oldFileNames in platform/values.yaml"
  type        = list(string)
  default     = []
  validation {
    condition     = length(var.old_names) == length(distinct(var.old_names)) && alltrue([for name in var.old_names : endswith(name, ".${var.domain}")])
    error_message = "Every name once, and below our domain."
  }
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
