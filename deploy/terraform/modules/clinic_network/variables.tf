variable "clinic_id" {
  description = "Herald clinic id, e.g. clinic_riverside_pc. Used in names, tags and Cognito's custom:clinic_id."
  type        = string
  validation {
    condition     = can(regex("^clinic_[a-z0-9_]{3,40}$", var.clinic_id))
    error_message = "Use clinic_ followed by lower-case letters, digits or underscores."
  }
}

variable "clinic_name" {
  description = "Display name, e.g. Riverside Primary Care."
  type        = string
}

variable "domain_name" {
  description = "The clinic's web address without https://, e.g. riverside.heraldhealth.com."
  type        = string
}

variable "wearables_domain_name" {
  description = "Open Wearables address for this clinic, e.g. wearables.riverside.heraldhealth.com. Empty skips Open Wearables."
  type        = string
  default     = ""
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone that holds domain_name."
  type        = string
}

variable "timezone" {
  type    = string
  default = "America/New_York"
}

variable "api_image" {
  description = "Full ECR image reference for the API, e.g. <acct>.dkr.ecr.us-east-2.amazonaws.com/herald-api:v2.8.0"
  type        = string
}

variable "web_image" {
  description = "Full ECR image reference for the web app, built with FASTAPI_INTERNAL_URL=http://api.herald.internal:8002 (the same for every clinic: each network has its own private DNS)"
  type        = string
}

variable "open_wearables_image" {
  description = "Open Wearables backend image. Empty skips the service (for example while testing with WHOOP off)."
  type        = string
  default     = ""
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "db_allocated_storage_gb" {
  type    = number
  default = 50
}

variable "db_multi_az" {
  description = "Keep true for production. A staging network can set false to halve the database cost."
  type        = bool
  default     = true
}

variable "api_cpu" {
  type    = number
  default = 512
}

variable "api_memory" {
  type    = number
  default = 1024
}

variable "web_desired_count" {
  type    = number
  default = 2
}

variable "log_retention_days" {
  description = "CloudWatch log retention. 2192 days is six years, the HIPAA documentation period."
  type        = number
  default     = 2192
}

variable "alarm_email" {
  description = "Where CloudWatch alarms go. Empty creates the topic without a subscription."
  type        = string
  default     = ""
}

variable "extra_environment" {
  description = "Non-secret settings from provision_clinic.py's clinic.env (name = value)."
  type        = map(string)
  default     = {}
}

variable "secret_names" {
  nullable    = false
  description = "Settings kept in Secrets Manager as herald/<clinic_id>/<NAME>. Terraform creates them empty; deploy/scripts/fill_secrets.py generates the app keys and a person sets vendor values. DATABASE_URL is made by Terraform and not listed here. Every listed secret needs a value before the services start, so list only what this network uses."
  type        = list(string)
  default = [
    "WINSLOW_SESSION_SECRET", "WINSLOW_JOB_TOKEN", "WINSLOW_DELIVERY_KEY", "WINSLOW_DOCUMENT_KEY",
    "WINSLOW_TOKEN_KEY", "WINSLOW_CALENDAR_KEY", "WINSLOW_VAPID_PUBLIC_KEY", "WINSLOW_VAPID_PRIVATE_KEY", "OPEN_WEARABLES_API_KEY",
    "OPEN_WEARABLES_WEBHOOK_SECRET", "OPEN_WEARABLES_SDK_APP_SECRET", "TELNYX_API_KEY", "DEXCOM_CLIENT_SECRET",
    "FORUM_CLINIC_KEY",
  ]
}

variable "tags" {
  type    = map(string)
  default = {}
}

variable "api_desired_count" {
  description = "API containers that serve requests. One more runs the scheduler (7 AM worklist, lab feed poll)."
  type        = number
  default     = 2
}

variable "bedrock_model_ids" {
  description = "Bedrock model ids the API may call. Bedrock stays off in the app until WINSLOW_AWS_BAA_SIGNED=true."
  type        = list(string)
  default     = []
}

variable "email_from" {
  description = "SES sender for worklist and invite email, e.g. care@riverside.heraldhealth.com. The domain must be verified in SES."
  type        = string
  default     = ""
}

variable "open_wearables_environment" {
  description = "Non-secret Open Wearables settings (see its own docs for names)."
  type        = map(string)
  default     = {}
}

variable "open_wearables_secret_names" {
  description = "Open Wearables secrets, created empty as herald/<clinic_id>/ow/<NAME> (its database URL, signing keys, vendor app secrets)."
  type        = list(string)
  default     = []
}

variable "brand_name" {
  description = "Product name in staff invite emails and on the sign-in page."
  type        = string
  default     = "Herald Health"
}

variable "auth_domain_prefix" {
  description = "Cognito hosted sign-in prefix (<prefix>.auth.<region>.amazoncognito.com). Empty uses herald-<clinic>."
  type        = string
  default     = ""
}

variable "deletion_protection" {
  description = "Protect the database, load balancer and sign-in pool from deletion. Keep true for real clinics; a staging network may set false so it can be torn down."
  type        = bool
  default     = true
}

variable "ses_domain" {
  description = "Domain to verify in SES for sending email (DKIM records go in hosted_zone_id). Empty skips it."
  type        = string
  default     = ""
}

variable "cognito_threat_protection" {
  description = "Cognito threat protection (compromised credentials, adaptive sign-in). Needs the Plus tier, about $0.02 per active user a month."
  type        = bool
  default     = true
}

variable "permissions_boundary_arn" {
  description = "Permissions boundary put on every IAM role this module creates (deploy/iam/workload-boundary.json). Required when Terraform runs as the kind-terraform-deployer role."
  type        = string
  default     = ""
}
