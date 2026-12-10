# Account-wide pieces shared by every clinic: container image repositories and the GitHub image push role.
# The state bucket, lock table and GitHub identity provider come first, from deploy/iam/bootstrap_account.sh.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
  # Partial config: terraform init -backend-config="bucket=herald-terraform-state-<account>" -backend-config=../backend.hcl
  backend "s3" {
    key = "shared.tfstate"
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "github_repository" {
  description = "owner/name of the GitHub repository whose Actions may push images."
  type        = string
  default     = "jadamsnj/herald-health"
}

variable "permissions_boundary_arn" {
  description = "Boundary for the image push role (deploy/iam/workload-boundary.json); empty for none."
  type        = string
  default     = ""
}

resource "aws_ecr_repository" "repo" {
  for_each             = toset(["herald-api", "herald-web", "open-wearables"])
  name                 = each.value
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "KMS"
  }
}

resource "aws_ecr_lifecycle_policy" "repo" {
  for_each   = aws_ecr_repository.repo
  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 50 release images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 50 }
      action       = { type = "expire" }
    }]
  })
}

# GitHub Actions pushes release images (x86_64, the shape ECS runs) with short-lived credentials:
# no AWS keys stored in GitHub. The role can push to these repositories and nothing else.
# Created once by deploy/iam/bootstrap_account.sh, with the state bucket and lock table.
data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

resource "aws_iam_role" "image_push" {
  name                 = "herald-github-image-push"
  permissions_boundary = var.permissions_boundary_arn == "" ? null : var.permissions_boundary_arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike   = { "token.actions.githubusercontent.com:sub" = ["repo:${var.github_repository}:ref:refs/heads/*", "repo:${var.github_repository}:environment:kind-staging"] }
      }
    }]
  })
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "image_push" {
  role = aws_iam_role.image_push.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect = "Allow"
        Action = ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
        "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeImages"]
        Resource = [for r in aws_ecr_repository.repo : r.arn]
      },
    ]
  })
}

output "image_push_role_arn" {
  description = "Set as the GitHub repository variable AWS_IMAGE_PUSH_ROLE_ARN."
  value       = aws_iam_role.image_push.arn
}

output "repositories" {
  value = { for k, r in aws_ecr_repository.repo : k => r.repository_url }
}
