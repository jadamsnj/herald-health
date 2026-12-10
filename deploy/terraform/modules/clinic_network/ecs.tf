# Containers: the API (requests), one API copy that runs the scheduler, the web app, optional Open Wearables,
# and a one-off migration task that every release runs before the new API starts.

resource "aws_ecs_cluster" "this" {
  name = "herald-${local.name}"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
  tags = local.tags
}

resource "aws_service_discovery_private_dns_namespace" "this" {
  name = "herald.internal"
  vpc  = aws_vpc.this.id
  tags = local.tags
}

resource "aws_service_discovery_service" "api" {
  name = "api"
  dns_config {
    namespace_id   = aws_service_discovery_private_dns_namespace.this.id
    routing_policy = "MULTIVALUE"
    dns_records {
      type = "A"
      ttl  = 10
    }
  }
  health_check_custom_config {
    failure_threshold = 1
  }
}

resource "aws_secretsmanager_secret" "app" {
  for_each                = toset(var.secret_names)
  name                    = "herald/${var.clinic_id}/${each.value}"
  kms_key_id              = aws_kms_key.clinic.arn
  recovery_window_in_days = 30
  tags                    = local.tags
}

resource "aws_secretsmanager_secret" "ow" {
  for_each                = local.ow ? toset(var.open_wearables_secret_names) : toset([])
  name                    = "herald/${var.clinic_id}/ow/${each.value}"
  kms_key_id              = aws_kms_key.clinic.arn
  recovery_window_in_days = 30
  tags                    = local.tags
}

locals {
  public_url = "https://${var.domain_name}"
  api_environment = merge({
    WINSLOW_ENV                  = "production"
    WINSLOW_AUTH_MODE            = "cognito"
    WINSLOW_CLINIC_ID            = var.clinic_id
    WINSLOW_CLINIC_NAME          = var.clinic_name
    WINSLOW_TIMEZONE             = var.timezone
    WINSLOW_PUBLIC_URL           = local.public_url
    WINSLOW_AUDIT_LOG            = "true"
    WINSLOW_DB_TLS               = "enforced"
    WINSLOW_DB_ENCRYPTED_AT_REST = "true"
    WINSLOW_SCHEDULER_ENABLED    = "false"
    AWS_REGION                   = local.region
    COGNITO_ISSUER               = "https://cognito-idp.${local.region}.amazonaws.com/${aws_cognito_user_pool.this.id}"
    COGNITO_CLIENT_ID            = aws_cognito_user_pool_client.web.id
    COGNITO_DOMAIN               = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${local.region}.amazoncognito.com"
    COGNITO_USER_POOL_ID         = aws_cognito_user_pool.this.id
    LAB_FEED_BUCKET              = aws_s3_bucket.lab_drop.id
    OPEN_WEARABLES_URL           = local.ow ? "https://${var.wearables_domain_name}" : ""
    WINSLOW_EMAIL_FROM           = var.email_from
    WINSLOW_VAPID_SUBJECT        = "https://${var.domain_name}"
  }, var.extra_environment)

  api_secrets = concat([{ name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn }],
  [for n in var.secret_names : { name = n, valueFrom = aws_secretsmanager_secret.app[n].arn }])

  log_options = {
    for svc in ["api", "scheduler", "web", "migrate", "ow"] : svc => {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = "/herald/${var.clinic_id}/${svc == "scheduler" || svc == "migrate" ? "api" : svc}"
        "awslogs-region"        = local.region
        "awslogs-stream-prefix" = svc
      }
    }
  }

  api_container = {
    name                   = "api"
    image                  = var.api_image
    essential              = true
    readonlyRootFilesystem = false
    portMappings           = [{ containerPort = 8002, protocol = "tcp" }]
    secrets                = local.api_secrets
    linuxParameters        = { initProcessEnabled = true }
  }
}

resource "aws_ecs_task_definition" "api" {
  family                   = "herald-${local.name}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([merge(local.api_container, {
    environment      = [for k, v in local.api_environment : { name = k, value = v }]
    logConfiguration = local.log_options["api"]
  })])
  tags = local.tags
}

resource "aws_ecs_task_definition" "scheduler" {
  family                   = "herald-${local.name}-scheduler"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([merge(local.api_container, {
    environment      = [for k, v in merge(local.api_environment, { WINSLOW_SCHEDULER_ENABLED = "true" }) : { name = k, value = v }]
    logConfiguration = local.log_options["scheduler"]
  })])
  tags = local.tags
}

resource "aws_ecs_task_definition" "migrate" {
  family                   = "herald-${local.name}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions = jsonencode([merge(local.api_container, {
    name             = "migrate"
    portMappings     = []
    command          = ["python", "migrate.py"]
    environment      = [for k, v in local.api_environment : { name = k, value = v }]
    logConfiguration = local.log_options["migrate"]
  })])
  tags = local.tags
}

# One-off, first deploy only: creates the herald_app role and database from the RDS master login.
resource "aws_ecs_task_definition" "db_bootstrap" {
  family                   = "herald-${local.name}-db-bootstrap"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.web_task.arn
  container_definitions = jsonencode([{
    name      = "db-bootstrap"
    image     = var.api_image
    essential = true
    command   = ["python", "bootstrap_db.py"]
    environment = [
      { name = "DB_HOST", value = aws_db_instance.this.address },
      { name = "DB_MASTER_DATABASE", value = aws_db_instance.this.db_name },
    ]
    secrets = [
      { name = "DB_MASTER_USER", valueFrom = "${aws_db_instance.this.master_user_secret[0].secret_arn}:username::" },
      { name = "DB_MASTER_PASSWORD", valueFrom = "${aws_db_instance.this.master_user_secret[0].secret_arn}:password::" },
      { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
    ]
    logConfiguration = local.log_options["migrate"]
  }])
  tags = local.tags
}

resource "aws_ecs_task_definition" "web" {
  family                   = "herald-${local.name}-web"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.web_task.arn
  container_definitions = jsonencode([{
    name         = "web"
    image        = var.web_image
    essential    = true
    portMappings = [{ containerPort = 3000, protocol = "tcp" }]
    environment = [
      { name = "NEXT_PUBLIC_CLINIC_NAME", value = var.clinic_name },
      { name = "FASTAPI_INTERNAL_URL", value = "http://api.herald.internal:8002" },
    ]
    logConfiguration = local.log_options["web"]
  }])
  tags = local.tags
}

resource "aws_ecs_service" "api" {
  name                              = "api"
  cluster                           = aws_ecs_cluster.this.id
  task_definition                   = aws_ecs_task_definition.api.arn
  desired_count                     = var.api_desired_count
  launch_type                       = "FARGATE"
  health_check_grace_period_seconds = 60
  enable_execute_command            = false
  propagate_tags                    = "SERVICE"
  network_configuration {
    subnets         = aws_subnet.private[*].id
    security_groups = [aws_security_group.tasks.id]
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = 8002
  }
  service_registries {
    registry_arn = aws_service_discovery_service.api.arn
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  depends_on = [aws_lb_listener.https]
  tags       = local.tags
}

resource "aws_ecs_service" "scheduler" {
  name            = "scheduler"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.scheduler.arn
  desired_count   = 1 # exactly one, so the 7 AM worklist is sent once
  launch_type     = "FARGATE"
  propagate_tags  = "SERVICE"
  # Stop the old scheduler before starting the new one so two never overlap.
  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100
  network_configuration {
    subnets         = aws_subnet.private[*].id
    security_groups = [aws_security_group.tasks.id]
  }
  tags = local.tags
}

resource "aws_ecs_service" "web" {
  name                              = "web"
  cluster                           = aws_ecs_cluster.this.id
  task_definition                   = aws_ecs_task_definition.web.arn
  desired_count                     = var.web_desired_count
  launch_type                       = "FARGATE"
  health_check_grace_period_seconds = 60
  propagate_tags                    = "SERVICE"
  network_configuration {
    subnets         = aws_subnet.private[*].id
    security_groups = [aws_security_group.tasks.id]
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.web.arn
    container_name   = "web"
    container_port   = 3000
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  depends_on = [aws_lb_listener.https]
  tags       = local.tags
}

# Open Wearables (self-hosted): WHOOP, Garmin, Oura and the other cloud wearables. Its own settings live in
# Secrets Manager under herald/<clinic_id>/ow/ and are added by the person deploying (see README).
resource "aws_ecs_task_definition" "ow" {
  count                    = local.ow ? 1 : 0
  family                   = "herald-${local.name}-open-wearables"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.web_task.arn
  container_definitions = jsonencode([{
    name             = "open-wearables"
    image            = var.open_wearables_image
    essential        = true
    portMappings     = [{ containerPort = 8000, protocol = "tcp" }]
    environment      = [for k, v in merge({ PUBLIC_URL = "https://${var.wearables_domain_name}" }, var.open_wearables_environment) : { name = k, value = v }]
    secrets          = [for n in var.open_wearables_secret_names : { name = n, valueFrom = aws_secretsmanager_secret.ow[n].arn }]
    logConfiguration = local.log_options["ow"]
  }])
  tags = local.tags
}

resource "aws_ecs_service" "ow" {
  count           = local.ow ? 1 : 0
  name            = "open-wearables"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.ow[0].arn
  desired_count   = 1
  launch_type     = "FARGATE"
  propagate_tags  = "SERVICE"
  network_configuration {
    subnets         = aws_subnet.private[*].id
    security_groups = [aws_security_group.tasks.id]
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.ow[0].arn
    container_name   = "open-wearables"
    container_port   = 8000
  }
  depends_on = [aws_lb_listener.https]
  tags       = local.tags
}
