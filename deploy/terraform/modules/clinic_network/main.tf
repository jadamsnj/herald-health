# One Herald clinic network: its own VPC, database, containers, sign-in pool, keys and logs.
# Nothing here is shared with another clinic except the container images (see ../../shared).

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name   = replace(var.clinic_id, "_", "-")
  azs    = slice(data.aws_availability_zones.available.names, 0, 2)
  region = data.aws_region.current.name
  tags   = merge(var.tags, { "herald:clinic" = var.clinic_id, "herald:managed-by" = "terraform" })
  ow     = var.open_wearables_image != "" && var.wearables_domain_name != ""
}

# ---------- encryption key (database, logs, secrets, lab drop bucket) ----------

resource "aws_kms_key" "clinic" {
  description             = "Herald ${var.clinic_id}: patient data at rest"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAdmin"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "CloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.${local.region}.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
        Condition = { ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${local.region}:${data.aws_caller_identity.current.account_id}:log-group:/herald/${var.clinic_id}/*" } }
      },
    ]
  })
  tags = local.tags
}

resource "aws_kms_alias" "clinic" {
  name          = "alias/herald-${local.name}"
  target_key_id = aws_kms_key.clinic.key_id
}
