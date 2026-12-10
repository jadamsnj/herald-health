#!/usr/bin/env bash
# One-time setup of the Kind Health - Staging account, run by an administrator in AWS CloudShell (us-east-2):
#
#   git clone https://github.com/jadamsnj/herald-health && cd herald-health && git checkout claude/project-thread-8izta3
#   ZONE_ID=$(aws route53 list-hosted-zones-by-name --dns-name staging.kindsignals.com --query 'HostedZones[0].Id' --output text | cut -d/ -f3)
#   ZONE_ID=$ZONE_ID bash deploy/iam/bootstrap_account.sh
#
# Creates, and on re-run updates:
#   - herald-workload-boundary: the ceiling for every IAM role Terraform makes
#   - kind-deployer-* policies and the kind-terraform-deployer role Terraform runs as. GitHub Actions may
#     assume it only from the repository's kind-staging and kind-staging-plan environments (no AWS keys
#     stored anywhere); account administrators may assume it too, for CloudShell use.
#   - the Terraform state bucket and lock table, and GitHub's OIDC identity provider
# Prints names and ARNs only.
set -euo pipefail
REPO=${REPO:-jadamsnj/herald-health}
REGION=${REGION:-us-east-2}
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
: "${ZONE_ID:?set ZONE_ID to the staging.kindsignals.com hosted zone id}"
[ "$ACCOUNT_ID" = "840448280926" ] || { echo "This is account $ACCOUNT_ID, not Kind Health - Staging. Stopping."; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
render() { sed -e "s/\${ACCOUNT_ID}/$ACCOUNT_ID/g; s/\${REGION}/$REGION/g; s/\${ZONE_ID}/$ZONE_ID/g" "$HERE/$1.json"; }

upsert_policy() {  # policy-name file
  local arn="arn:aws:iam::$ACCOUNT_ID:policy/$1"
  if aws iam get-policy --policy-arn "$arn" >/dev/null 2>&1; then
    for v in $(aws iam list-policy-versions --policy-arn "$arn" --query 'Versions[?!IsDefaultVersion].VersionId' --output text); do
      aws iam delete-policy-version --policy-arn "$arn" --version-id "$v"; done
    aws iam create-policy-version --policy-arn "$arn" --set-as-default --policy-document "$(render "$2")" >/dev/null
  else
    aws iam create-policy --policy-name "$1" --policy-document "$(render "$2")" >/dev/null
  fi
  echo "$arn"
}

# GitHub OIDC identity provider
OIDC_ARN="arn:aws:iam::$ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1 || \
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com \
    --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 1c58a3a8518e8759bf075b76b750d4f2df264fcd >/dev/null
echo "OIDC provider: $OIDC_ARN"

# Terraform state: versioned, encrypted, private, TLS only; plus the lock table.
STATE_BUCKET="herald-terraform-state-$ACCOUNT_ID"
if ! aws s3api head-bucket --bucket "$STATE_BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$STATE_BUCKET" --region "$REGION" --create-bucket-configuration LocationConstraint="$REGION" >/dev/null
fi
aws s3api put-public-access-block --bucket "$STATE_BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$STATE_BUCKET" --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "$STATE_BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"aws:kms"},"BucketKeyEnabled":true}]}'
aws s3api put-bucket-policy --bucket "$STATE_BUCKET" --policy "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"TLSOnly\",\"Effect\":\"Deny\",\"Principal\":\"*\",\"Action\":\"s3:*\",\"Resource\":[\"arn:aws:s3:::$STATE_BUCKET\",\"arn:aws:s3:::$STATE_BUCKET/*\"],\"Condition\":{\"Bool\":{\"aws:SecureTransport\":\"false\"}}}]}"
echo "State bucket: $STATE_BUCKET"
if ! aws dynamodb describe-table --table-name herald-terraform-locks --region "$REGION" >/dev/null 2>&1; then
  aws dynamodb create-table --table-name herald-terraform-locks --region "$REGION" --billing-mode PAY_PER_REQUEST \
    --attribute-definitions AttributeName=LockID,AttributeType=S --key-schema AttributeName=LockID,KeyType=HASH >/dev/null
  aws dynamodb wait table-exists --table-name herald-terraform-locks --region "$REGION"
fi
aws dynamodb update-continuous-backups --table-name herald-terraform-locks --region "$REGION" \
  --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true >/dev/null
echo "Lock table: herald-terraform-locks"

# Boundary, deployer policies, deployer role
upsert_policy herald-workload-boundary workload-boundary
ROLE=kind-terraform-deployer
TRUST=$(cat <<JSON
{"Version":"2012-10-17","Statement":[
 {"Sid":"GitHubStagingEnvironments","Effect":"Allow","Principal":{"Federated":"$OIDC_ARN"},"Action":"sts:AssumeRoleWithWebIdentity",
  "Condition":{"StringEquals":{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
   "token.actions.githubusercontent.com:sub":["repo:$REPO:environment:kind-staging","repo:$REPO:environment:kind-staging-plan"]}}},
 {"Sid":"AccountAdmins","Effect":"Allow","Principal":{"AWS":"arn:aws:iam::$ACCOUNT_ID:root"},"Action":"sts:AssumeRole"}]}
JSON
)
if aws iam get-role --role-name $ROLE >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name $ROLE --policy-document "$TRUST"
else
  aws iam create-role --role-name $ROLE --assume-role-policy-document "$TRUST" --max-session-duration 7200 \
    --description "Runs Terraform for Kind Health staging" >/dev/null
fi
for p in deployer-network-compute deployer-data-identity deployer-iam-state; do
  arn=$(upsert_policy "kind-$p" "$p")
  aws iam attach-role-policy --role-name $ROLE --policy-arn "$arn"
done
echo "Deployer role: arn:aws:iam::$ACCOUNT_ID:role/$ROLE"
echo
echo "Next, in GitHub (Settings > Environments): create kind-staging-plan (no reviewers) and kind-staging"
echo "(required reviewer: you). Settings > Variables > Actions: AWS_DEPLOY_ROLE_ARN = the deployer role ARN above."
