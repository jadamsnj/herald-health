# Copy this folder to clinics/<clinic_id>/ for each new clinic. Every clinic has its own state file.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
  backend "s3" {
    # Fill from the shared stack's outputs. key must be unique per clinic.
    # bucket         = "herald-terraform-state-xxxx"
    # key            = "clinics/clinic_example.tfstate"
    # region         = "us-east-2"
    # dynamodb_table = "herald-terraform-locks"
    # encrypt        = true
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "us-east-2"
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
  hosted_zone_id        = var.clinic.hosted_zone_id
  timezone              = lookup(var.clinic, "timezone", "America/New_York")
  api_image             = var.clinic.api_image
  web_image             = var.clinic.web_image
  open_wearables_image  = lookup(var.clinic, "open_wearables_image", "")
  wearables_domain_name = lookup(var.clinic, "wearables_domain_name", "")
  vpc_cidr              = lookup(var.clinic, "vpc_cidr", "10.40.0.0/16")
  db_multi_az           = lookup(var.clinic, "db_multi_az", true)
  alarm_email           = lookup(var.clinic, "alarm_email", "")
  email_from            = lookup(var.clinic, "email_from", "")
  bedrock_model_ids     = lookup(var.clinic, "bedrock_model_ids", [])
  extra_environment     = lookup(var.clinic, "extra_environment", {})

  open_wearables_environment  = lookup(var.clinic, "open_wearables_environment", {})
  open_wearables_secret_names = lookup(var.clinic, "open_wearables_secret_names", [])
}

output "clinic" {
  value = module.clinic
}
