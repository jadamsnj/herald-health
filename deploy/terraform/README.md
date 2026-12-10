# Herald Health infrastructure (Terraform)

One AWS network per clinic, as described in [docs/deploy-runbook.md](../../docs/deploy-runbook.md).
Nothing here has been applied to a real AWS account yet. CI checks formatting, validates every stack,
and runs `terraform test` (a full plan and apply against mocked AWS with a synthetic clinic).

```
deploy/terraform/
  shared/                    once per AWS account: ECR repositories, state bucket, lock table
  modules/clinic_network/    everything one clinic needs (below)
  clinics/example/           copy to clinics/<clinic_id>/ for each clinic; one state file each
```

## What one clinic gets

| File | Pieces |
|---|---|
| `network.tf` | VPC with 2 public and 2 private subnets, NAT, S3 endpoint, flow logs of rejected traffic, security groups (internet → load balancer → containers → database) |
| `edge.tf` | ACM certificate (DNS-validated), ALB (HTTPS only, TLS 1.2+, access logs), DNS records, WAF (AWS common rules plus a per-IP rate limit). `/api/*`, `/auth/*`, `/healthz`, `/connect`, `/check-in`, `/assets/*` go to the API; everything else to the web app; the wearables host name to Open Wearables |
| `database.tf` | RDS PostgreSQL 16, KMS-encrypted, TLS required, Multi-AZ, 35-day backups, deletion protection, master password managed by RDS |
| `ecs.tf` | Fargate cluster; services `api` (requests), `scheduler` (exactly one, runs the 7 AM worklist and lab-feed poll), `web`, optional `open-wearables`; one-off task `migrate`; private DNS `api.herald.internal`; Secrets Manager entries `herald/<clinic_id>/<NAME>` (created empty) |
| `cognito.tf` | Staff sign-in pool: MFA required, invite-only, `custom:clinic_id`, groups `winslow-admins`, `winslow-clinicians`, `winslow-coordinators`, hosted sign-in with PKCE |
| `storage.tf` | Lab drop bucket for Quest/Labcorp HL7 files: KMS, versioned, TLS-only, no public access |
| `iam.tf` | Least-privilege roles: containers read only this clinic's secrets; the API may use the lab bucket, this clinic's user pool, SES, and the listed Bedrock models |
| `monitoring.tf` | KMS-encrypted log groups kept six years; alarms for API 5xx, unhealthy containers, database CPU and storage, scheduler down, and any `audit write failed` |

## First time in an AWS account

1. Sign the AWS BAA in AWS Artifact. Use a HIPAA-eligible region (default us-east-2).
2. As an administrator in CloudShell: `ZONE_ID=<zone id> bash deploy/iam/bootstrap_account.sh`. It makes the
   state bucket, lock table, GitHub identity provider, the `herald-workload-boundary` ceiling and the
   `kind-terraform-deployer` role (policies in `deploy/iam/`). Every role Terraform creates must carry the
   boundary (`permissions_boundary_arn`).
3. Apply `shared/` (image repositories and the GitHub image push role), then each clinic. For Kind Health
   staging, `.github/workflows/deploy-staging.yml` does all of this with an approval step; see
   [docs/kind-staging-deploy.md](../../docs/kind-staging-deploy.md).
4. Images are built for linux/amd64 in CI and tagged `sha-<commit>`; build them on a Mac only with
   `--platform linux/amd64`.

The DATABASE_URL secret (with a generated password for the `herald_app` role) is made by Terraform, and
the `db_bootstrap` task creates that role and database from the RDS-managed master login.
`deploy/scripts/fill_secrets.py` generates the app keys straight into Secrets Manager.

## New clinic

1. `python backend/provision_clinic.py ... --env-only` (runbook section 3, step 1) for the clinic's
   settings file.
2. `cp -r clinics/example clinics/<clinic_id>`; fill the backend block (key `clinics/<clinic_id>.tfstate`)
   and copy `terraform.tfvars.example` to `terraform.tfvars` (git-ignored). Put the non-secret lines of
   `clinic.env` that Terraform doesn't set under `extra_environment`. Give each clinic its own `vpc_cidr`.
3. `terraform init && terraform plan -out plan && terraform apply plan`. The first apply waits for the
   certificate to validate (a few minutes).
4. **Secrets.** `terraform output -json clinic | jq -r .secrets_to_fill.value[]` lists the empty secrets.
   Set each one (`aws secretsmanager put-secret-value --secret-id <name> --secret-string file://value`)
   using the generation hints in `clinic.env`. Never paste a value into chat, git or a ticket.
5. **Database role.** With the RDS-managed master secret (`database_master_secret_arn`), from a one-off
   task in the private subnets, create the app's own role and use it for `DATABASE_URL`:
   ```sql
   CREATE ROLE herald_app LOGIN PASSWORD '<generated>';
   CREATE DATABASE herald OWNER herald_app;
   ```
   `DATABASE_URL = postgresql+asyncpg://herald_app:<generated>@<database_endpoint>:5432/herald?ssl=require`
6. **Schema and clinic record.** Run the `migrate` task once (below), then
   `python provision_clinic.py <same arguments without --env-only>` as a one-off task.
7. **Restart** the services so they pick up the secrets: `aws ecs update-service --force-new-deployment`
   for `api`, `scheduler` and `web`.
8. **Open Wearables** (when `open_wearables_image` is set): give it its own database on the same RDS
   instance (`CREATE DATABASE open_wearables`), list its settings in `open_wearables_environment` and
   `open_wearables_secret_names` (they are created empty as `herald/<clinic_id>/ow/<NAME>`), and point its
   webhook at `https://<domain>/api/v1/webhooks/open-wearables`.
9. **Lab feeds by SFTP** (optional): create an AWS Transfer Family SFTP server with the lab drop bucket as
   storage, one user per lab, home directory `/<bucket>/<clinic_id>/<feed_id>/incoming`. HTTPS feeds need
   nothing extra.
10. **SES**: verify the clinic's sending domain and request production access before setting `email_from`.
11. Continue with the runbook from "Consent document" (section 3, step 5).

## Releases

```
aws ecs run-task --cluster herald-<clinic> --task-definition herald-<clinic>-migrate --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<private_subnet_ids>],securityGroups=[<task_security_group_id>]}"
```
Wait for it to exit 0, then set the new image tags in `terraform.tfvars` and `terraform apply`. The
scheduler stops before its replacement starts, so the 7 AM worklist never goes out twice.

## What Terraform does not do

- Secret values (step 4), the AWS BAA, vendor BAAs (Telnyx), SES production access, WHOOP and EHR
  developer registrations.
- CloudTrail and AWS Config: turn these on once per account (or organization), not per clinic.
- Open Wearables' Redis or worker processes, if the version you deploy needs them.
