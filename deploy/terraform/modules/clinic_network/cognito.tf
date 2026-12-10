# Staff sign-in for this clinic only. MFA is required; the custom:clinic_id attribute ties every token to
# this clinic, and the API refuses tokens from any other clinic.

resource "aws_cognito_user_pool" "this" {
  name                     = "herald-${local.name}"
  mfa_configuration        = "ON"
  deletion_protection      = var.deletion_protection ? "ACTIVE" : "INACTIVE"
  user_pool_tier           = var.cognito_threat_protection ? "PLUS" : "ESSENTIALS"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  software_token_mfa_configuration {
    enabled = true
  }
  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 3
  }
  admin_create_user_config {
    allow_admin_create_user_only = true # no self sign-up: staff are invited from Admin, Staff
    invite_message_template {
      email_subject = "Your ${var.clinic_name} ${var.brand_name} sign-in"
      email_message = "You've been invited to ${var.brand_name} at ${var.clinic_name}. Your username is {username} and your temporary password is {####}. Sign in at https://${var.domain_name}."
      sms_message   = "${var.brand_name}: username {username}, temporary password {####}"
    }
  }
  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
  schema {
    name                     = "clinic_id"
    attribute_data_type      = "String"
    mutable                  = false
    developer_only_attribute = false
    string_attribute_constraints {
      min_length = 3
      max_length = 64
    }
  }
  dynamic "user_pool_add_ons" {
    for_each = var.cognito_threat_protection ? [1] : []
    content {
      advanced_security_mode = "ENFORCED"
    }
  }
  tags = local.tags
}

resource "aws_cognito_user_pool_domain" "this" {
  domain       = var.auth_domain_prefix != "" ? var.auth_domain_prefix : "herald-${local.name}"
  user_pool_id = aws_cognito_user_pool.this.id
}

resource "aws_cognito_user_pool_client" "web" {
  name                                 = "herald-web"
  user_pool_id                         = aws_cognito_user_pool.this.id
  generate_secret                      = false # public client with PKCE
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = ["https://${var.domain_name}/auth/callback"]
  logout_urls                          = ["https://${var.domain_name}/"]
  id_token_validity                    = 60
  access_token_validity                = 60
  refresh_token_validity               = 12
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
  read_attributes               = ["email", "name", "custom:clinic_id"]
  write_attributes              = ["email", "name"]
  prevent_user_existence_errors = "ENABLED"
}

resource "aws_cognito_user_group" "groups" {
  for_each     = toset(["winslow-admins", "winslow-clinicians", "winslow-coordinators"])
  name         = each.value
  user_pool_id = aws_cognito_user_pool.this.id
}
