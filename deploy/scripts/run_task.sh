#!/usr/bin/env bash
# Run a one-off ECS task in a clinic network and wait for it; exits with the container's exit code.
#   run_task.sh <cluster> <task-family> <subnets,comma> <security-group> [command-json]
set -euo pipefail
CLUSTER=$1 FAMILY=$2 SUBNETS=$3 SG=$4 CMD=${5:-}
NET="awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}"
ARGS=(--cluster "$CLUSTER" --task-definition "$FAMILY" --launch-type FARGATE --network-configuration "$NET")
if [ -n "$CMD" ]; then
  CONTAINER=$(aws ecs describe-task-definition --task-definition "$FAMILY" --query 'taskDefinition.containerDefinitions[0].name' --output text)
  ARGS+=(--overrides "{\"containerOverrides\":[{\"name\":\"$CONTAINER\",\"command\":$CMD}]}")
fi
TASK=$(aws ecs run-task "${ARGS[@]}" --query 'tasks[0].taskArn' --output text)
echo "Started $FAMILY: ${TASK##*/}"
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK"
CODE=$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" --query 'tasks[0].containers[0].exitCode' --output text)
REASON=$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" --query 'tasks[0].stoppedReason' --output text)
echo "$FAMILY exited $CODE ($REASON)"
[ "$CODE" = "None" ] && exit 1
exit "$CODE"
