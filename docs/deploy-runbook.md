# Herald Health deploy runbook

How to stand up and run a clinic network on AWS. Written 2026-12-09 for v1 (API 2.7.4 plus the v1
workflow work). Nothing here has been run against a real AWS account yet: treat the first clinic as
the dry run and correct this page as you go.

## 1. Shape of a clinic network

Each clinic gets its own network. Nothing is shared between clinics except the container images.

| Piece | AWS service | Notes |
|---|---|---|
| API (`backend/Dockerfile`) | ECS Fargate service, 2 tasks | One task runs the scheduler (`WINSLOW_SCHEDULER_ENABLED=true`), the other has it off. |
| Web app (`web-v3/Dockerfile`) | ECS Fargate service, 2 tasks | Built with `FASTAPI_INTERNAL_URL` pointing at the API's internal address. |
| Load balancer | ALB with an ACM certificate | HTTPS only; HTTP redirects to HTTPS. Path `/healthz` goes to the API for health checks. Everything else goes to the web app, which forwards `/api/v1/*`, `/auth/*`, `/connect`, `/check-in` and `/assets/*` to the API. |
| Database | RDS PostgreSQL 16, Multi-AZ | Storage encrypted with a KMS key, `rds.force_ssl=1`, automated backups 35 days, deletion protection on, not publicly reachable. |
| Secrets | Secrets Manager `herald/<clinic_id>/*` | Injected into tasks as environment variables. Never in images, git or chat. |
| Staff sign-in | Cognito user pool (one per clinic) | Groups `winslow-admins`, `winslow-clinicians`, `winslow-coordinators`; custom attribute `custom:clinic_id`; MFA required. |
| Wearables | Open Wearables, self-hosted per clinic | Its own ECS service and database. Svix webhooks to `https://<clinic>/api/v1/webhooks/open-wearables`. |
| Email | SES (verified domain, production access) | Worklist emails carry counts and a link only. |
| Text messages | Telnyx messaging profile | Pages and sign-in links; no readings. |
| AI | Bedrock (Converse) | Only used with patient data once `WINSLOW_AWS_BAA_SIGNED=true`. |
| Logs | CloudWatch Logs (encrypted, 6-year retention), CloudTrail on | The app's access log lives in the `audit_events` table. |

All of this belongs in an AWS account covered by the AWS BAA, in a HIPAA-eligible region (us-east-2
is the default in settings).

## 2. One-time setup (Herald team)

1. **AWS BAA.** Accept the AWS Business Associate Addendum in AWS Artifact for the organization's
   accounts. Only use HIPAA-eligible services for patient data.
2. **Vendor BAAs.** Telnyx (texts) and any email provider other than SES. Open Wearables is
   self-hosted, so it runs inside the AWS boundary.
3. **Container registry.** Create ECR repositories `herald-api` and `herald-web`. Build and push from
   CI on each release tag:
   ```
   docker build -t <acct>.dkr.ecr.us-east-2.amazonaws.com/herald-api:<tag> backend
   docker build --build-arg FASTAPI_INTERNAL_URL=http://api.herald.internal:8002 \
     -t <acct>.dkr.ecr.us-east-2.amazonaws.com/herald-web:<tag> web-v3
   ```
   The web image depends on the API's internal address, so build it per environment if that differs.
4. **WHOOP and other cloud wearables.** Register Herald's developer app with each vendor once; each
   clinic's Open Wearables tenant uses those credentials.
5. **EHR.** Register a SMART Backend Services client with each EHR vendor (Epic, athena, eClinicalWorks).
   Make an RS384 key pair per clinic; give the vendor the public key and keep the private key in
   Secrets Manager, mounted as a file with mode 600 (`FHIR_PRIVATE_KEY_PATH`).

## 3. New clinic network

1. **Settings file.** From `backend/`, against nothing yet:
   ```
   python provision_clinic.py --clinic-id clinic_riverside_pc --name "Riverside Primary Care" \
     --short-name Riverside --timezone America/New_York --url https://riverside.heraldhealth.com \
     --providers apple,whoop --operator <your-name> --out ../deploy/clinics --env-only
   ```
   This writes `deploy/clinics/clinic_riverside_pc/clinic.env` with every non-secret setting and the
   list of secrets to create. It never makes or prints a secret.
2. **Secrets.** Create each `herald/<clinic_id>/<NAME>` secret listed at the bottom of `clinic.env`
   in Secrets Manager, using the generation hint next to it. Rotate the database password and the
   session secret every 90 days.
3. **Infrastructure.** Apply the Terraform stack for the clinic: copy `deploy/terraform/clinics/example`
   to `clinics/<clinic_id>/` and follow [deploy/terraform/README.md](../deploy/terraform/README.md).
   It builds everything in section 1, creates the empty secrets, and fills the Cognito settings itself.
4. **Database and clinic record.** Run the `migrate` task once, then run as an ECS task with the
   clinic's settings: `python provision_clinic.py <same arguments without --env-only>`. It brings the
   schema to the latest Alembic revision and creates the clinic's profile row. Re-running it refuses to
   overwrite; use `--update` to change the clinic.
5. **Consent document.** Put the clinic's reviewed authorization text at `WINSLOW_CONSENT_FILE`.
   Changing the text makes patients consent again.
6. **Open Wearables.** Point its webhook at the clinic's API, copy the signing secret into
   `OPEN_WEARABLES_WEBHOOK_SECRET`, and allow only the Svix sending addresses to reach the webhook
   path (security group or WAF rule).
7. **Readiness.** In a one-off task: `python hipaa.py`. Every required check must pass. Then set
   `WINSLOW_ENV=production`; from then on the API refuses to start if a check fails.
8. **First admin.** Create the clinic admin in the Cognito pool, add them to `winslow-admins`, set
   `custom:clinic_id`. They sign in, open Admin, and set branding, devices and thresholds. Staff then
   choose their role and channels under Settings.
9. **Smoke test with a synthetic patient** (never a real one): invite, consent, connect a test WHOOP
   or Apple Watch, see data under the portal and on the worklist the next morning, then revoke the
   patient. Check the Admin access log shows each step.
10. **Schedule.** Either set the FHIR settings (`FHIR_BASE_URL`, `FHIR_TOKEN_URL`, `FHIR_CLIENT_ID`,
    `FHIR_PRIVATE_KEY_PATH`, `FHIR_KEY_ID`) so the 6:30 run pulls the day's visits, or have the
    clinic upload the day's CSV on the Schedule page.

## 4. Releases

1. CI must be green on the pull request (backend tests on PostgreSQL, Companion tests, web build,
   image build and health check).
2. Take an RDS snapshot.
3. Run the `migrate` task (`python migrate.py`, Alembic) with the new image and wait for it to exit 0.
   A database made before Alembic is adopted on its first run: missing tables and columns are added
   and nothing existing is changed. `python migrate.py --check` reports any difference between the
   database and the code.
4. Update the ECS services to the new image tag. The ALB drains old tasks.
5. Check `/healthz`, sign in, and open the Admin security readiness tab.

Rollback: redeploy the previous image tag. Keep each migration additive (add, never rename or drop, in
the same release that stops using a column) so the old code runs against the new schema. Restore the snapshot only if data was damaged.

## 5. Operations

- **Daily jobs.** 6:30 prepare (scoring, BP patterns, EHR schedule), 7:00 worklist, 8:30 catch-up, all
  in the clinic's time zone, on the scheduler task. If that task is down, call
  `POST /api/v1/jobs/run-daily-pipeline` with the job token from a scheduled EventBridge task.
- **Alarms.** ALB 5xx rate, `/healthz` failures, RDS CPU and free storage, `audit write failed` in the
  API logs (the access log could not be written), and a missing 7:00 notification.
- **Access reviews.** Monthly, a clinic admin reviews the Admin access log for unusual access. For a
  patient's request for an accounting of access, filter the log by their patient ID.
- **Incidents.** Revoke the affected staff in Cognito, rotate secrets in Secrets Manager, export the
  access log for the window, and follow the breach-notification policy.
- **Leaving.** A patient's "Stop sharing" revokes the device tokens at once. Deleting a clinic network
  means a final RDS snapshot kept per the retention policy, then deleting the stack.

## 6. Local and CI

- `docker compose up --build` runs PostgreSQL, the API in demo mode and the web app on
  http://localhost:3000, with synthetic data only.
- Tests: from `backend/`, with `WINSLOW_INTEGRATION_TESTS=true` and a database whose name contains
  `validation`, run `python -m unittest discover -s tests -p 'test_*.py'`.
