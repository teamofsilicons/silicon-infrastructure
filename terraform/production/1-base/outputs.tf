# ---- for people ----

output "dns_records" {
  description = "To add by hand at Namecheap, so that AWS gives us the certificates. `host` is what goes into the field Host there. They stay for ever: each renewal needs them"
  value = [for r in module.certificates.records : {
    type  = r.type
    host  = trimsuffix(r.name, ".${var.domain}")
    value = r.value
    why   = "certificate of ${r.for_name}"
  }]
}

output "missing_rights" {
  description = "Rights that an app asks for in needs.yaml and does not have yet, because aws_resources names no target. Should be empty before the app is switched on"
  value       = local.missing_rights
}

output "buckets" {
  description = "App => name in needs.yaml => real bucket"
  value       = { for app, a in module.app : app => a.buckets if length(a.buckets) > 0 }
}

output "practice_buckets" {
  value = { for app, a in module.practice : app => a.buckets if length(a.buckets) > 0 }
}

output "image_stores" {
  value = module.registry.urls
}

output "github_roles" {
  value = { build = module.github.build_role_arns, record_release = module.github.record_release_role_arn }
}

# ---- for part 2 ----

output "for_cluster" {
  description = "Everything ../2-cluster needs from here"
  value = {
    name              = local.name
    region            = var.region
    domain            = var.domain
    vpc_id            = module.network.vpc_id
    server_subnet_ids = module.network.server_subnet_ids
    data_subnet_ids   = module.network.data_subnet_ids
    door_cidrs        = module.network.door_cidrs
    data_cidrs        = module.network.data_cidrs
    s3_cidrs          = module.network.s3_cidrs
    bucket_prefix     = var.bucket_prefix
    existing_buckets  = { for app, a in module.app : app => a.existing_buckets if length(a.existing_buckets) > 0 }
    roles             = { for app, a in module.app : app => a.role_arn }
    practice_roles    = { for app, a in module.practice : app => a.role_arn }
    watch_role        = aws_iam_role.watch.arn
    network_cidr      = var.network_cidr
    has_nat           = false # without one, a server needs a public address of its own to call out
    # Only certificates that AWS has accepted. One that still waits for its DNS record would block the whole load balancer.
    ready_certificates = module.certificates.ready
    hosts              = { for app, n in local.apps : app => n.host }
    also_hosts         = { for app, n in local.apps : app => n.also_hosts if length(n.also_hosts) > 0 }
    valkey_apps        = [for app, n in local.apps : app if n.valkey]
    # Apps with a direct entrance besides HTTPS.
    quic_names = { for app, n in local.apps : app => n.certificate if n.certificate != "" }
  }

  precondition {
    condition     = length(local.mistakes) == 0
    error_message = "Settings that don't fit to apps/*/needs.yaml:\n- ${join("\n- ", local.mistakes)}"
  }
}
