# Kind Health staging: the first test clinic, winslow.staging.kindsignals.com. Synthetic patient data only.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
  # terraform init -backend-config="bucket=herald-terraform-state-<account>" -backend-config=../../backend.hcl
  backend "s3" {
    key = "clinics/clinic_winslow_staging.tfstate"
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = lookup(var.clinic, "aws_account_id", null) == null ? null : [var.clinic.aws_account_id]
}

variable "region" {
  type    = string
  default = "us-east-2"
}

# Reuse the hosted zone that already exists for the clinic's domain; Terraform never creates or changes the zone.
data "aws_route53_zone" "existing" {
  name         = var.clinic.hosted_zone_name
  private_zone = false
}

variable "image_tag" {
  description = "Release image tag pushed by the deploy workflow, e.g. sha-7f677a8."
  type        = string
  default     = "unset"
}

locals {
  registry = "${var.clinic.aws_account_id}.dkr.ecr.${var.region}.amazonaws.com"
}

variable "clinic" {
  description = "Everything the clinic_network module takes; see terraform.tfvars.example."
  type        = any
}

module "clinic" {
  source = "../../modules/clinic_network"

  clinic_id             = var.clinic.clinic_id
  clinic_name           = var.clinic.clinic_name
  domain_name           = var.clinic.domain_name
  hosted_zone_id        = data.aws_route53_zone.existing.zone_id
  timezone              = lookup(var.clinic, "timezone", "America/New_York")
  api_image             = "${local.registry}/herald-api:${var.image_tag}"
  web_image             = "${local.registry}/herald-web:${var.image_tag}"
  open_wearables_image  = lookup(var.clinic, "open_wearables_image", "")
  wearables_domain_name = lookup(var.clinic, "wearables_domain_name", "")
  vpc_cidr              = lookup(var.clinic, "vpc_cidr", "10.40.0.0/16")
  db_multi_az           = lookup(var.clinic, "db_multi_az", true)
  alarm_email           = lookup(var.clinic, "alarm_email", "")
  email_from            = lookup(var.clinic, "email_from", "")
  bedrock_model_ids     = lookup(var.clinic, "bedrock_model_ids", [])
  extra_environment     = lookup(var.clinic, "extra_environment", {})

  brand_name                = lookup(var.clinic, "brand_name", "Herald Health")
  auth_domain_prefix        = lookup(var.clinic, "auth_domain_prefix", "")
  deletion_protection       = lookup(var.clinic, "deletion_protection", true)
  ses_domain                = lookup(var.clinic, "ses_domain", "")
  cognito_threat_protection = lookup(var.clinic, "cognito_threat_protection", true)
  db_instance_class         = lookup(var.clinic, "db_instance_class", "db.t4g.medium")
  db_allocated_storage_gb   = lookup(var.clinic, "db_allocated_storage_gb", 50)
  api_desired_count         = lookup(var.clinic, "api_desired_count", 2)
  web_desired_count         = lookup(var.clinic, "web_desired_count", 2)
  log_retention_days        = lookup(var.clinic, "log_retention_days", 2192)
  secret_names              = lookup(var.clinic, "secret_names", null)
  permissions_boundary_arn  = lookup(var.clinic, "permissions_boundary_arn", "")

  open_wearables_environment  = lookup(var.clinic, "open_wearables_environment", {})
  open_wearables_secret_names = lookup(var.clinic, "open_wearables_secret_names", [])
}

output "clinic" {
  value = module.clinic
}
