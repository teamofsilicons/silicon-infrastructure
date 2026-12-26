# Mails when something needs a person. AWS charges 10 cents a month for each alarm; the first ten are free.

terraform {
  required_providers {
    aws = { source = "hashicorp/aws" }
  }
}

variable "name" {
  type = string
}

variable "emails" {
  type = set(string)
}

variable "cluster_name" {
  type = string
}

variable "database_id" {
  type = string
}

variable "database_class" {
  type = string
}

variable "max_connections" {
  type = number
}

variable "log_group" {
  type = string
}

variable "log_gb_a_day" {
  type = number
}

variable "load_balancer" {
  description = "Name of the public load balancer. Null until the cluster has made it"
  type        = string
  default     = null
}

data "aws_lb" "public" {
  count = var.load_balancer == null ? 0 : 1
  name  = var.load_balancer
}

locals {
  bursts   = startswith(var.database_class, "db.t")
  database = { DBInstanceIdentifier = var.database_id }

  alarms = merge(
    {
      database-connections = {
        why       = "More than 60% of the database's connections are in use. At 100% apps can't connect any more"
        namespace = "AWS/RDS", metric = "DatabaseConnections", dimensions = local.database
        statistic = "Maximum", over = true, threshold = floor(var.max_connections * 0.6), minutes = 5, times = 2, missing = "breaching"
      }
      database-busy = {
        why       = "The database's processor has been more than half busy for 30 minutes"
        namespace = "AWS/RDS", metric = "CPUUtilization", dimensions = local.database
        statistic = "Average", over = true, threshold = 50, minutes = 5, times = 6, missing = "missing"
      }
      database-memory = {
        why       = "The database has had less than 300 MB of free memory for 15 minutes"
        namespace = "AWS/RDS", metric = "FreeableMemory", dimensions = local.database
        statistic = "Average", over = false, threshold = 300 * 1000 * 1000, minutes = 5, times = 3, missing = "missing"
      }
      database-space = {
        why       = "The database has less than 3 GB free, and it did not grow by itself"
        namespace = "AWS/RDS", metric = "FreeStorageSpace", dimensions = local.database
        statistic = "Minimum", over = false, threshold = 3 * 1000 * 1000 * 1000, minutes = 5, times = 6, missing = "missing"
      }
      pods-without-server = {
        why       = "Programs wait for a server. Maybe the limits of the node pools in platform/ are reached"
        namespace = "AWS/EKS", metric = "scheduler_pending_pods_UNSCHEDULABLE", dimensions = { ClusterName = var.cluster_name }
        statistic = "Minimum", over = true, threshold = 0, minutes = 5, times = 3, missing = "missing"
      }
      logs-too-many = {
        why       = "More than ${var.log_gb_a_day} GB of logs in a day, at 50 cents and more per GB. Some program writes too much"
        namespace = "AWS/Logs", metric = "IncomingBytes", dimensions = { LogGroupName = var.log_group }
        statistic = "Sum", over = true, threshold = var.log_gb_a_day * 1000 * 1000 * 1000, minutes = 1440, times = 1, missing = "notBreaching"
      }
    },
    !local.bursts ? {} : {
      database-credits = {
        why       = "The database has been busier than its size is made for, and its saved-up time runs out"
        namespace = "AWS/RDS", metric = "CPUCreditBalance", dimensions = local.database
        statistic = "Minimum", over = false, threshold = 50, minutes = 5, times = 6, missing = "missing"
      }
      database-extra-cost = {
        why       = "The database is busy all the time and AWS charges extra for it, up to 88 dollars a month. Think about a larger size"
        namespace = "AWS/RDS", metric = "CPUSurplusCreditsCharged", dimensions = local.database
        statistic = "Maximum", over = true, threshold = 0, minutes = 60, times = 3, missing = "missing"
      }
    },
    var.load_balancer == null ? {} : {
      errors = {
        why       = "Our backends answered with more than 50 errors in 5 minutes, two times in a row"
        namespace = "AWS/ApplicationELB", metric = "HTTPCode_Target_5XX_Count", dimensions = { LoadBalancer = one(data.aws_lb.public[*].arn_suffix) }
        statistic = "Sum", over = true, threshold = 50, minutes = 5, times = 2, missing = "notBreaching"
      }
      no-backend = {
        why       = "The load balancer had nobody to send requests to"
        namespace = "AWS/ApplicationELB", metric = "HTTPCode_ELB_503_Count", dimensions = { LoadBalancer = one(data.aws_lb.public[*].arn_suffix) }
        statistic = "Sum", over = true, threshold = 20, minutes = 5, times = 2, missing = "notBreaching"
      }
    },
  )
}

resource "aws_sns_topic" "this" {
  name = "${var.name}-alarms"
}

# Each address gets a mail from AWS once and has to click on the link in it.
resource "aws_sns_topic_subscription" "mail" {
  for_each  = var.emails
  topic_arn = aws_sns_topic.this.arn
  protocol  = "email"
  endpoint  = each.key
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each            = local.alarms
  alarm_name          = "${var.name}-${each.key}"
  alarm_description   = each.value.why
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = each.value.statistic
  comparison_operator = each.value.over ? "GreaterThanThreshold" : "LessThanThreshold"
  threshold           = each.value.threshold
  period              = each.value.minutes * 60
  evaluation_periods  = each.value.times
  treat_missing_data  = each.value.missing
  alarm_actions       = [aws_sns_topic.this.arn]
  ok_actions          = [aws_sns_topic.this.arn]
}

output "load_balancer_address" {
  value = one(data.aws_lb.public[*].dns_name)
}

output "topic_arn" {
  value = aws_sns_topic.this.arn
}
