# Kind Health staging, first test clinic. No secrets in this file: they live in Secrets Manager.
# terraform plan -var-file=winslow.tfvars -out plan
region = "us-east-2"

clinic = {
  aws_account_id   = "840448280926" # Kind Health - Staging; Terraform refuses to run against any other account
  clinic_id        = "clinic_winslow_staging"
  clinic_name      = "Winslow (staging)"
  brand_name       = "Kind Health"
  domain_name      = "winslow.staging.kindsignals.com"
  hosted_zone_name = "staging.kindsignals.com" # existing zone, reused as is
  timezone         = "America/New_York"

  # Every role Terraform makes carries this ceiling (created by deploy/iam/create_deployer_role.sh).
  permissions_boundary_arn = "arn:aws:iam::840448280926:policy/herald-workload-boundary"

  # Images: herald-api and herald-web from this account's ECR, tagged by the deploy workflow (-var image_tag=...).

  # Phase 1 (Apple Watch through the Companion, BLE cuff): no Open Wearables.
  # Phase 2 (WHOOP): set an image and wearables.winslow.staging.kindsignals.com, plus its settings.
  open_wearables_image  = ""
  wearables_domain_name = ""

  auth_domain_prefix = "kind-winslow-staging"
  ses_domain         = "winslow.staging.kindsignals.com"
  email_from         = "care@winslow.staging.kindsignals.com"
  alarm_email        = "" # an ops inbox; AWS emails it once to confirm

  # Staging sizing: one container each, single-AZ small database, easy to tear down.
  vpc_cidr                = "10.40.0.0/16"
  db_instance_class       = "db.t4g.small"
  db_allocated_storage_gb = 20
  db_multi_az             = false
  api_desired_count       = 1
  web_desired_count       = 1
  deletion_protection     = false
  log_retention_days      = 90

  # Only the secrets this network uses (each must have a value before the services start).
  # Add TELNYX_API_KEY for texts, DEXCOM_CLIENT_SECRET for Dexcom, OPEN_WEARABLES_* in phase 2.
  secret_names = [
    "WINSLOW_SESSION_SECRET", "WINSLOW_JOB_TOKEN", "WINSLOW_DELIVERY_KEY", "WINSLOW_DOCUMENT_KEY",
    "WINSLOW_TOKEN_KEY", "WINSLOW_CALENDAR_KEY", "WINSLOW_VAPID_PUBLIC_KEY", "WINSLOW_VAPID_PRIVATE_KEY",
  ]

  # Bedrock: the BAA is active, but leave models off until the first synthetic run works.
  bedrock_model_ids = []

  extra_environment = {
    WINSLOW_AWS_BAA_SIGNED   = "true"
    WINSLOW_MOBILE_PROVIDERS = "apple"
    WINSLOW_DEPLOYMENT       = "staging"
  }
}
