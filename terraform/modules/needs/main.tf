# Reads apps/*/needs.yaml and checks it. No AWS here, only reading.
# A mistake in one of these files stops Terraform before anything is changed.

variable "apps_dir" {
  description = "Folder with one folder per app, each with a needs.yaml"
  type        = string
}

variable "skip" {
  description = "Apps that get nothing here, for example the sample app"
  type        = set(string)
  default     = []
}

locals {
  files = { for f in fileset(var.apps_dir, "*/needs.yaml") : dirname(f) => yamldecode(file("${var.apps_dir}/${f}")) }
  raw   = { for folder, n in local.files : folder => n if !contains(var.skip, folder) }

  known_keys = ["name", "group", "host", "also_hosts", "postgres", "postgres_users", "files", "aws", "valkey", "other", "tcp", "udp", "certificate", "calls_server", "secrets", "migrate_secrets", "images"]

  # The same shape for every app, whatever its file leaves out.
  apps = {
    for folder, n in local.raw : folder => {
      group = try(n.group, "app")
      host  = try(n.host, "")
      # Older names of the same backend that installed programs still use. They share the certificate of `host`.
      also_hosts = sort(try(n.also_hosts[*], []))
      files = [
        for f in try(coalesce(n.files, []), []) : {
          name    = f.name
          browser = try(f.browser, false) == true
        }
      ]
      aws      = distinct(try(coalesce(n.aws, []), []))
      valkey   = try(n.valkey, false) == true
      postgres = try(n.postgres, false) == true
      # One more name that only the certificate helper of this app may ask a certificate for (Stream's QUIC address).
      certificate = try(coalesce(n.certificate, ""), "")
      images      = distinct(try(coalesce(n.images, []), []))
      # Secrets only the migrate job may see. The server uses the same role, so the role refuses them.
      only_migrate = sort(setsubtract(try(coalesce(n.migrate_secrets, []), []), try(coalesce(n.secrets, []), [])))
      database     = replace(folder, "-", "_")
      # "api" becomes hook_api. A name with "_" in it stays exactly as written.
      database_users = [
        for u in distinct(try(coalesce(n.postgres_users, []), [])) :
        length(regexall("_", u)) > 0 ? u : "${replace(folder, "-", "_")}_${replace(u, "-", "_")}"
      ]
    }
  }

  hosts = flatten([for app, n in local.apps : concat([n.host], n.also_hosts)])

  repositories = flatten([for app, n in local.apps : concat(["silicon/${app}"], [for i in n.images : "silicon/${app}-${i}"])])

  bucket_names = flatten([for app, n in local.apps : [for f in n.files : "${app}-${f.name}"]])

  # Every name in the database server. The database has the app's name, and so has its owner, if there is no migrator. Terraform does not make them (move/new-database.sh
  # does), it only stops when two apps want the same one.
  database_names = flatten([for app, n in local.apps : concat([n.database], n.database_users) if n.postgres])

  reserved = ["argocd", "default", "github", "platform", "watch"]

  mistakes = concat(
    [for folder, n in local.raw : "${folder}: the folder and `name` must be the same" if try(n.name, "") != folder],
    [for folder, n in local.raw : "${folder}: use lower case letters, digits and -, at most 30, starting with a letter" if !can(regex("^[a-z][a-z0-9-]{0,28}[a-z0-9]$", folder))],
    [for folder, n in local.raw : "${folder}: this name is taken by a part of the cluster" if contains(local.reserved, folder) || startswith(folder, "kube-") || endswith(folder, "-practice") || endswith(folder, "-watch")],
    flatten([for folder, n in local.raw : [for k in setsubtract(keys(n), local.known_keys) : "${folder}: unknown line `${k}`"]]),
    [for app, n in local.apps : "${app}: `host` is missing or not a plain host name" if !can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", n.host))],
    flatten([for app, n in local.apps : [for h in n.also_hosts : "${app}: `${h}` in `also_hosts` is not a plain host name" if !can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", h))]]),
    [for app, n in local.apps : "${app}: at most 9 names in `also_hosts`, because AWS puts 10 on one certificate" if length(n.also_hosts) > 9],
    [for h in distinct(local.hosts) : "the host ${h} is asked for twice" if length([for x in local.hosts : x if x == h]) > 1],
    # "a" with bucket "b-c" and "a-b" with bucket "c" would get the same name.
    [for name in distinct(local.bucket_names) : "two apps would get the same bucket `${name}`" if length([for b in local.bucket_names : b if b == name]) > 1],
    [for app, n in local.apps : "${app}: asks for a right over files (s3), but has no bucket" if length(n.files) == 0 && anytrue([for a in n.aws : startswith(a, "s3:")])],
    # Only exact rights. Rights over sign-ins and roles would let an app give itself more.
    flatten([for app, n in local.apps : [for a in n.aws : "${app}: `${a}` is not one exact right such as lambda:InvokeFunction" if !can(regex("^[a-z0-9-]+:[A-Za-z0-9]+$", a))]]),
    flatten([for app, n in local.apps : [for a in n.aws : "${app}: `${a}` could change who may do what, so no app gets it" if can(regex("^(iam|sts|organizations|account|sso|sso-admin|eks|ecr|kms|secretsmanager):", a))]]),
    flatten([for app, n in local.apps : [for f in n.files : "${app}: bucket name `${f.name}` may only have lower case letters, digits and -" if !can(regex("^[a-z0-9][a-z0-9-]*[a-z0-9]$", f.name))]]),
    [for app, n in local.apps : "${app}: two buckets have the same name" if length(n.files) != length(distinct(n.files[*].name))],
    [for name in distinct(local.repositories) : "image store `${name}` is asked for twice" if length([for r in local.repositories : r if r == name]) > 1],
    [for name in distinct(local.database_names) : "database user `${name}` is asked for twice" if length([for d in local.database_names : d if d == name]) > 1],
    [for name in distinct(local.database_names) : "database user `${name}`: use lower case letters, digits and _, at most 63, no name of the server itself" if !can(regex("^[a-z][a-z0-9_]{0,62}$", name)) || can(regex("^(postgres|rds.*|pg_.*|silicon_admin)$", name))],
  )
}

output "apps" {
  description = "Every app with what it may have"
  value       = local.apps

  precondition {
    condition     = length(local.mistakes) == 0
    error_message = "Mistakes in apps/*/needs.yaml:\n- ${join("\n- ", local.mistakes)}"
  }
}

output "repositories" {
  description = "ECR repositories: one per app, one more for each worker with its own image"
  value       = toset(local.repositories)
}
