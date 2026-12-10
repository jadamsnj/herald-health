resource "aws_db_subnet_group" "this" {
  name       = "herald-${local.name}"
  subnet_ids = aws_subnet.private[*].id
  tags       = local.tags
}

resource "aws_db_parameter_group" "this" {
  name   = "herald-${local.name}-pg16"
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_connections"
    value = "1"
  }
  tags = local.tags
}

# The master password is generated and kept by RDS in Secrets Manager; it never appears in state.
# The app connects as its own role (herald_app); see the README for the one-time SQL.
# The app's own database login (not the master). Terraform makes the password and the DATABASE_URL
# secret; the db_bootstrap task (ecs.tf) creates the role and database with it. The password is in the
# Terraform state, which lives in the KMS-encrypted state bucket.
resource "random_password" "app_db" {
  length  = 40
  special = false
}

resource "aws_secretsmanager_secret" "database_url" {
  name                    = "herald/${var.clinic_id}/DATABASE_URL"
  kms_key_id              = aws_kms_key.clinic.arn
  recovery_window_in_days = 30
  tags                    = local.tags
}

resource "aws_secretsmanager_secret_version" "database_url" {
  secret_id     = aws_secretsmanager_secret.database_url.id
  secret_string = "postgresql+asyncpg://herald_app:${random_password.app_db.result}@${aws_db_instance.this.address}:5432/herald_app?ssl=require"
}

resource "aws_db_instance" "this" {
  identifier                      = "herald-${local.name}"
  engine                          = "postgres"
  engine_version                  = "16"
  instance_class                  = var.db_instance_class
  allocated_storage               = var.db_allocated_storage_gb
  max_allocated_storage           = var.db_allocated_storage_gb * 4
  storage_type                    = "gp3"
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.clinic.arn
  db_name                         = "herald"
  username                        = "herald_admin"
  manage_master_user_password     = true
  master_user_secret_kms_key_id   = aws_kms_key.clinic.arn
  db_subnet_group_name            = aws_db_subnet_group.this.name
  vpc_security_group_ids          = [aws_security_group.db.id]
  parameter_group_name            = aws_db_parameter_group.this.name
  multi_az                        = var.db_multi_az
  publicly_accessible             = false
  backup_retention_period         = 35
  copy_tags_to_snapshot           = true
  deletion_protection             = var.deletion_protection
  skip_final_snapshot             = false
  final_snapshot_identifier       = "herald-${local.name}-final"
  auto_minor_version_upgrade      = true
  performance_insights_enabled    = true
  performance_insights_kms_key_id = aws_kms_key.clinic.arn
  enabled_cloudwatch_logs_exports = ["postgresql"]
  tags                            = local.tags
}
