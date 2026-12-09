output "url" {
  value = "https://${var.domain_name}"
}

output "cluster_name" {
  value = aws_ecs_cluster.this.name
}

output "migrate_task_definition" {
  description = "Run this once per release, before the API update (see README)."
  value       = aws_ecs_task_definition.migrate.family
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "task_security_group_id" {
  value = aws_security_group.tasks.id
}

output "database_endpoint" {
  value = aws_db_instance.this.address
}

output "database_master_secret_arn" {
  description = "RDS-managed master password. Use it once to create the herald_app role, then put that role's URL in DATABASE_URL."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.this.id
}

output "cognito_client_id" {
  value = aws_cognito_user_pool_client.web.id
}

output "lab_drop_bucket" {
  value = aws_s3_bucket.lab_drop.id
}

output "secrets_to_fill" {
  description = "Secrets Terraform created empty. Set each value with aws secretsmanager put-secret-value."
  value       = concat([for s in aws_secretsmanager_secret.app : s.name], [for s in aws_secretsmanager_secret.ow : s.name])
}

output "alarm_topic_arn" {
  value = aws_sns_topic.alarms.arn
}
