resource "aws_cloudwatch_log_group" "app" {
  for_each          = toset(["api", "web", "ow"])
  name              = "/herald/${var.clinic_id}/${each.value}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.clinic.arn
  tags              = local.tags
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/herald/${var.clinic_id}/flow"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.clinic.arn
  tags              = local.tags
}

resource "aws_sns_topic" "alarms" {
  name              = "herald-${local.name}-alarms"
  kms_master_key_id = "alias/aws/sns"
  tags              = local.tags
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  alarms = {
    api-5xx = {
      namespace = "AWS/ApplicationELB", metric = "HTTPCode_Target_5XX_Count", stat = "Sum", threshold = 10, cmp = "GreaterThanThreshold"
      dims      = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.api.arn_suffix }
      text      = "The API returned more than 10 server errors in 5 minutes."
    }
    api-unhealthy = {
      namespace = "AWS/ApplicationELB", metric = "UnHealthyHostCount", stat = "Maximum", threshold = 0, cmp = "GreaterThanThreshold"
      dims      = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.api.arn_suffix }
      text      = "An API container is failing its health check."
    }
    web-unhealthy = {
      namespace = "AWS/ApplicationELB", metric = "UnHealthyHostCount", stat = "Maximum", threshold = 0, cmp = "GreaterThanThreshold"
      dims      = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.web.arn_suffix }
      text      = "A web container is failing its health check."
    }
    db-cpu = {
      namespace = "AWS/RDS", metric = "CPUUtilization", stat = "Average", threshold = 80, cmp = "GreaterThanThreshold"
      dims      = { DBInstanceIdentifier = aws_db_instance.this.identifier }
      text      = "Database CPU above 80%."
    }
    db-storage = {
      namespace = "AWS/RDS", metric = "FreeStorageSpace", stat = "Minimum", threshold = 5 * 1024 * 1024 * 1024, cmp = "LessThanThreshold"
      dims      = { DBInstanceIdentifier = aws_db_instance.this.identifier }
      text      = "Database has less than 5 GB free."
    }
    scheduler-down = {
      namespace = "ECS/ContainerInsights", metric = "RunningTaskCount", stat = "Minimum", threshold = 1, cmp = "LessThanThreshold"
      dims      = { ClusterName = aws_ecs_cluster.this.name, ServiceName = aws_ecs_service.scheduler.name }
      text      = "The scheduler is not running: the 7 AM worklist and lab feed polling will not happen."
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each            = local.alarms
  alarm_name          = "herald-${local.name}-${each.key}"
  alarm_description   = each.value.text
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  statistic           = each.value.stat
  dimensions          = each.value.dims
  period              = 300
  evaluation_periods  = 1
  threshold           = each.value.threshold
  comparison_operator = each.value.cmp
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = local.tags
}

# The access log must never silently stop: hipaa.py logs "audit write failed" if a row can't be written.
resource "aws_cloudwatch_log_metric_filter" "audit_failure" {
  name           = "herald-${local.name}-audit-failure"
  log_group_name = aws_cloudwatch_log_group.app["api"].name
  pattern        = "\"audit write failed\""
  metric_transformation {
    name      = "AuditWriteFailures"
    namespace = "Herald/${var.clinic_id}"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "audit_failure" {
  alarm_name          = "herald-${local.name}-audit-failure"
  alarm_description   = "The access log failed to record at least one event. Check the API logs now."
  namespace           = "Herald/${var.clinic_id}"
  metric_name         = "AuditWriteFailures"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  tags                = local.tags
}
