# Shared by every stack; the bucket (herald-terraform-state-<account>) is passed with -backend-config="bucket=...".
region         = "us-east-2"
dynamodb_table = "herald-terraform-locks"
encrypt        = true
