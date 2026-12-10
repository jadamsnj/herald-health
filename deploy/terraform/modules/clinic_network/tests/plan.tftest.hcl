# Offline plan test: mocked AWS (tests/mocks), synthetic clinic. Run: terraform init -backend=false && terraform test
mock_provider "aws" {
  source = "./tests/mocks"
}

variables {
  clinic_id                   = "clinic_example_pc"
  clinic_name                 = "Example Primary Care"
  domain_name                 = "example.heraldhealth.test"
  wearables_domain_name       = "wearables.example.heraldhealth.test"
  hosted_zone_id              = "Z0000000000000EXAMPLE"
  api_image                   = "000000000000.dkr.ecr.us-east-2.amazonaws.com/herald-api:test"
  web_image                   = "000000000000.dkr.ecr.us-east-2.amazonaws.com/herald-web:test"
  open_wearables_image        = "000000000000.dkr.ecr.us-east-2.amazonaws.com/open-wearables:test"
  bedrock_model_ids           = ["anthropic.claude-test"]
  open_wearables_secret_names = ["DATABASE_URL", "SECRET_KEY"]
}

run "full_clinic" {
  command = apply

  assert {
    condition     = aws_db_instance.this.storage_encrypted && aws_db_instance.this.deletion_protection
    error_message = "The database must be encrypted and protected from deletion."
  }
  assert {
    condition     = aws_db_instance.this.publicly_accessible == false
    error_message = "The database must not be reachable from the internet."
  }
  assert {
    condition     = aws_cognito_user_pool.this.mfa_configuration == "ON"
    error_message = "Staff sign-in must require MFA."
  }
  assert {
    condition     = aws_ecs_service.scheduler.desired_count == 1
    error_message = "Exactly one scheduler, so the 7 AM worklist goes out once."
  }
  assert {
    condition     = length(aws_ecs_service.ow) == 1 && length(aws_lb_listener_rule.ow) == 1
    error_message = "Open Wearables should be deployed when an image and domain are given."
  }
  assert {
    condition     = local.api_environment.WINSLOW_AUTH_MODE == "cognito" && local.api_environment.WINSLOW_ENV == "production"
    error_message = "Production networks run Cognito sign-in in production mode."
  }
  assert {
    condition     = aws_cloudwatch_log_group.app["api"].retention_in_days == 2192
    error_message = "Logs are kept six years."
  }
  assert {
    condition     = length(aws_secretsmanager_secret.app) == 14
    error_message = "Every app secret gets its own Secrets Manager entry."
  }
}

run "without_open_wearables" {
  command = plan
  variables {
    open_wearables_image  = ""
    wearables_domain_name = ""
    bedrock_model_ids     = []
  }
  assert {
    condition     = length(aws_ecs_service.ow) == 0 && length(aws_route53_record.ow) == 0
    error_message = "No Open Wearables pieces without an image."
  }
}

run "rejects_bad_clinic_id" {
  command = plan
  variables {
    clinic_id = "Riverside Clinic"
  }
  expect_failures = [var.clinic_id]
}

run "staging_sizing" {
  command = apply
  override_resource {
    target = aws_ses_domain_dkim.this[0]
    values = { dkim_tokens = ["tok1", "tok2", "tok3"] }
  }
  variables {
    open_wearables_image      = ""
    wearables_domain_name     = ""
    deletion_protection       = false
    db_multi_az               = false
    db_instance_class         = "db.t4g.small"
    api_desired_count         = 1
    web_desired_count         = 1
    ses_domain                = "example.heraldhealth.test"
    brand_name                = "Kind Health"
    cognito_threat_protection = true
  }
  assert {
    condition     = aws_db_instance.this.deletion_protection == false && aws_lb.this.enable_deletion_protection == false
    error_message = "Staging can be torn down."
  }
  assert {
    condition     = aws_cognito_user_pool.this.user_pool_tier == "PLUS" && length(aws_cognito_user_pool.this.user_pool_add_ons) == 1
    error_message = "Threat protection needs the Plus tier."
  }
  assert {
    condition     = length(aws_route53_record.dkim) == 3
    error_message = "SES DKIM records go into the existing zone."
  }
  assert {
    condition     = strcontains(aws_cognito_user_pool.this.admin_create_user_config[0].invite_message_template[0].email_subject, "Kind Health")
    error_message = "Invites carry the brand name."
  }
  assert {
    condition     = startswith(aws_secretsmanager_secret_version.database_url.secret_string, "postgresql+asyncpg://herald_app:") && strcontains(aws_secretsmanager_secret_version.database_url.secret_string, "ssl=require")
    error_message = "DATABASE_URL is generated for the app role with TLS."
  }
}
