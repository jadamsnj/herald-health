# Offline plan test: mocked AWS, synthetic clinic. Run: terraform init -backend=false && terraform test
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-2a", "us-east-2b", "us-east-2c"] }
  }
  mock_data "aws_region" {
    defaults = { name = "us-east-2" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "000000000000" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
  mock_data "aws_elb_service_account" {
    defaults = { arn = "arn:aws:iam::033677994240:root" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-2:000000000000:key/mock" }
  }
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::herald-mock", id = "herald-mock" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::000000000000:role/mock" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-2:000000000000:log-group:mock" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-2:000000000000:mock" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-2:000000000000:secret:mock" }
  }
  mock_resource "aws_cognito_user_pool" {
    defaults = { arn = "arn:aws:cognito-idp:us-east-2:000000000000:userpool/us-east-2_mock", id = "us-east-2_mock" }
  }
  mock_resource "aws_db_instance" {
    defaults = { master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:us-east-2:000000000000:secret:rds", kms_key_id = "", secret_status = "active" }] }
  }
  mock_resource "aws_acm_certificate" {
    defaults = { arn = "arn:aws:acm:us-east-2:000000000000:certificate/mock", domain_validation_options = [{ domain_name = "example.heraldhealth.test", resource_record_name = "_a.example.heraldhealth.test", resource_record_type = "CNAME", resource_record_value = "_b.acm-validations.aws" }, { domain_name = "wearables.example.heraldhealth.test", resource_record_name = "_c.wearables.example.heraldhealth.test", resource_record_type = "CNAME", resource_record_value = "_d.acm-validations.aws" }] }
  }
  mock_resource "aws_acm_certificate_validation" {
    defaults = { certificate_arn = "arn:aws:acm:us-east-2:000000000000:certificate/mock" }
  }
  mock_resource "aws_lb" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-2:000000000000:loadbalancer/app/mock/1", arn_suffix = "app/mock/1" }
  }
  mock_resource "aws_lb_target_group" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-2:000000000000:targetgroup/mock/1", arn_suffix = "targetgroup/mock/1" }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-2:000000000000:listener/app/mock/1/1" }
  }
  mock_resource "aws_wafv2_web_acl" {
    defaults = { arn = "arn:aws:wafv2:us-east-2:000000000000:regional/webacl/mock/1" }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = { arn = "arn:aws:ecs:us-east-2:000000000000:task-definition/mock:1" }
  }
  mock_resource "aws_service_discovery_service" {
    defaults = { arn = "arn:aws:servicediscovery:us-east-2:000000000000:service/mock" }
  }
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
