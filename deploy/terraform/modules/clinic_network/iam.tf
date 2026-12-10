data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# Pulls images, writes logs and reads this clinic's secrets (and nothing else) at container start.
resource "aws_iam_role" "execution" {
  name                 = "herald-${local.name}-execution"
  permissions_boundary = var.permissions_boundary_arn == "" ? null : var.permissions_boundary_arn
  assume_role_policy   = data.aws_iam_policy_document.ecs_assume.json
  tags                 = local.tags
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "execution_secrets" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = "arn:aws:secretsmanager:${local.region}:${data.aws_caller_identity.current.account_id}:secret:herald/${var.clinic_id}/*"
      },
      {
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = aws_db_instance.this.master_user_secret[0].secret_arn
      },
      { Effect = "Allow", Action = "kms:Decrypt", Resource = aws_kms_key.clinic.arn },
    ]
  })
}

# What the API itself may do: the lab bucket, this clinic's user pool, Bedrock and SES.
resource "aws_iam_role" "task" {
  name                 = "herald-${local.name}-api"
  permissions_boundary = var.permissions_boundary_arn == "" ? null : var.permissions_boundary_arn
  assume_role_policy   = data.aws_iam_policy_document.ecs_assume.json
  tags                 = local.tags
}

resource "aws_iam_role_policy" "task" {
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Sid      = "LabDropList"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.lab_drop.arn
      },
      {
        Sid      = "LabDropObjects"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.lab_drop.arn}/*"
      },
      {
        Sid      = "ClinicKey"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = aws_kms_key.clinic.arn
      },
      {
        Sid    = "StaffAccounts"
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminCreateUser", "cognito-idp:AdminAddUserToGroup", "cognito-idp:AdminRemoveUserFromGroup",
          "cognito-idp:AdminDisableUser", "cognito-idp:AdminEnableUser", "cognito-idp:AdminUserGlobalSignOut",
          "cognito-idp:AdminGetUser",
        ]
        Resource = aws_cognito_user_pool.this.arn
      },
      {
        Sid       = "Email"
        Effect    = "Allow"
        Action    = ["ses:SendEmail", "ses:SendRawEmail"]
        Resource  = "*"
        Condition = var.email_from == "" ? null : { StringEquals = { "ses:FromAddress" = var.email_from } }
      },
      ],
      length(var.bedrock_model_ids) == 0 ? [] : [{
        Sid    = "Bedrock"
        Effect = "Allow"
        Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:ApplyGuardrail"]
        Resource = concat(
          [for m in var.bedrock_model_ids : "arn:aws:bedrock:*::foundation-model/${m}"],
          [for m in var.bedrock_model_ids : "arn:aws:bedrock:${local.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${m}"],
          ["arn:aws:bedrock:${local.region}:${data.aws_caller_identity.current.account_id}:guardrail/*"],
        )
      }],
    )
  })
}

# The web app and Open Wearables need no AWS access of their own.
resource "aws_iam_role" "web_task" {
  name                 = "herald-${local.name}-web"
  permissions_boundary = var.permissions_boundary_arn == "" ? null : var.permissions_boundary_arn
  assume_role_policy   = data.aws_iam_policy_document.ecs_assume.json
  tags                 = local.tags
}

resource "aws_iam_role" "flow" {
  name                 = "herald-${local.name}-flow-logs"
  permissions_boundary = var.permissions_boundary_arn == "" ? null : var.permissions_boundary_arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "vpc-flow-logs.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = local.tags
}

resource "aws_iam_role_policy" "flow" {
  role = aws_iam_role.flow.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = "${aws_cloudwatch_log_group.flow.arn}:*"
    }]
  })
}
