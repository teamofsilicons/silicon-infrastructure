# Stands in for AWS. Terraform's tests then need no account. All numbers and names here are made up.

mock_data "aws_caller_identity" {
  defaults = { account_id = "000000000000" }
}
mock_data "aws_partition" {
  defaults = { partition = "aws" }
}
mock_data "aws_region" {
  defaults = { region = "ap-south-1" }
}
mock_data "aws_availability_zones" {
  defaults = { names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"] }
}
mock_data "aws_lb" {
  defaults = { dns_name = "example.ap-south-1.elb.amazonaws.com", arn_suffix = "app/example/0000000000000000" }
}
mock_resource "aws_iam_role" {
  defaults = { arn = "arn:aws:iam::000000000000:role/example" }
}
mock_resource "aws_vpc_endpoint" {
  defaults = { cidr_blocks = ["198.51.100.0/24"] }
}
mock_resource "aws_eks_cluster" {
  defaults = {
    vpc_config = { cluster_security_group_id = "sg-00000000000000000", vpc_id = "vpc-00000000000000000" }
  }
}
mock_resource "aws_db_instance" {
  defaults = { address = "db.example.internal", port = 5432 }
}
mock_resource "aws_elasticache_replication_group" {
  defaults = { primary_endpoint_address = "valkey.example.internal" }
}
mock_resource "aws_sns_topic" {
  defaults = { arn = "arn:aws:sns:ap-south-1:000000000000:example" }
}
mock_resource "aws_acm_certificate" {
  defaults = {
    arn    = "arn:aws:acm:ap-south-1:000000000000:certificate/00000000-0000-0000-0000-000000000000"
    status = "ISSUED"
    domain_validation_options = [{
      domain_name           = "example"
      resource_record_name  = "_0123.example.teamofsilicons.com."
      resource_record_type  = "CNAME"
      resource_record_value = "_4567.acm-validations.aws."
    }]
  }
}
