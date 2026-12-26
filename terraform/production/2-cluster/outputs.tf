# ---- for the person who sets up Argo CD ----

locals {
  # Plain texts or lists as JSON. The chart and platform/ get them from Argo CD, so none of this is in Git.
  argocd = {
    registry            = "${local.account}.dkr.ecr.${local.base.region}.amazonaws.com"
    region              = local.base.region
    bucket-prefix       = local.base.bucket_prefix
    bucket-names        = jsonencode(local.base.existing_buckets) # app => name in pod.yaml => bucket that was there before
    load-balancer-cidrs = jsonencode(local.base.door_cidrs)
    data-cidrs          = jsonencode(local.base.data_cidrs)
    s3-cidrs            = jsonencode(local.base.s3_cidrs)
    network-cidr        = local.base.network_cidr
    certificates        = jsonencode(values(local.base.ready_certificates))
    certificate-zone    = var.certificate_zone == null ? "" : var.certificate_zone
    certificate-zone-id = join("", aws_route53_zone.certificates[*].zone_id)
    log-group           = aws_cloudwatch_log_group.apps.name
    # For platform/ alone: its switches, all in one.
    platform = jsonencode({
      spot                 = var.spot
      cpuLimits            = var.spot ? { normal = 4, spot = 8, calls = 4 } : { normal = 8, spot = 0, calls = 4 }
      publicAddresses      = var.public_addresses
      internalLoadBalancer = var.internal_load_balancer
      certificates         = var.certificate_zone != null
    })
  }
}

output "argocd_settings" {
  description = "What the chart and platform/ need to know"
  value       = local.argocd

  precondition {
    condition     = var.public_addresses || local.base.has_nat
    error_message = "Servers without public addresses can't reach the internet: there is no NAT gateway in 1-base."
  }
}

output "argocd_cluster_secret" {
  description = "The same as one file for Kubernetes: terraform output -raw argocd_cluster_secret | kubectl apply -f -"
  value = yamlencode({
    apiVersion = "v1"
    kind       = "Secret"
    metadata = {
      name        = "in-cluster"
      namespace   = "argocd"
      labels      = { "argocd.argoproj.io/secret-type" = "cluster", "silicon/environment" = "production" }
      annotations = { for name, value in local.argocd : "silicon/${name}" => value }
    }
    stringData = {
      name   = "in-cluster"
      server = "https://kubernetes.default.svc"
      config = jsonencode({ tlsClientConfig = { insecure = false } })
    }
  })
}

# ---- for people ----

output "sign_in_to_the_cluster" {
  value = "aws eks update-kubeconfig --region ${local.base.region} --name ${module.cluster.name}"
}

output "database" {
  description = "For move/new-database.sh. The main password is in AWS Secrets Manager, not here"
  value       = { host = module.database.host, main_password_place = module.database.main_password_place }
}

output "valkey" {
  description = "App => address. No secret, because there is no password. Store it as the app's setting"
  value       = { for app, v in module.valkey : app => v.address }
}

output "dns_records_for_own_certificates" {
  description = "Only with certificate_zone: to add at Namecheap once"
  value = var.certificate_zone == null ? [] : concat(
    [for server in sort(try(aws_route53_zone.certificates[0].name_servers, [])) : { type = "NS", host = trimsuffix(var.certificate_zone, ".${local.base.domain}"), value = server }],
    [for app, name in local.base.quic_names : { type = "CNAME", host = "_acme-challenge.${trimsuffix(name, ".${local.base.domain}")}", value = "${replace(name, ".", "-")}.${var.certificate_zone}" }],
  )
}

# ---- for ../3-names ----

output "for_names" {
  value = {
    region        = local.base.region
    vpc_id        = local.base.vpc_id
    load_balancer = "${local.base.name}-internal"
    called_hosts  = { for app in local.base.called_apps : app => local.base.hosts[app] if contains(keys(local.base.hosts), app) }
  }
}
