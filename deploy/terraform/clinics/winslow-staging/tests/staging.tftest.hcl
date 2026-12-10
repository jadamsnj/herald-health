# Offline check of the real staging settings against mocked AWS:
#   terraform init -backend=false && terraform test -var-file=winslow.tfvars
mock_provider "aws" {
  source = "../../modules/clinic_network/tests/mocks"
}

run "winslow_staging_plan" {
  command = plan
  assert {
    condition     = module.clinic.url == "https://winslow.staging.kindsignals.com"
    error_message = "First test clinic address."
  }
  assert {
    condition     = data.aws_route53_zone.existing.name == "staging.kindsignals.com"
    error_message = "Reuses the existing staging zone."
  }
}
