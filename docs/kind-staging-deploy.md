# Kind Health staging: deploy plan for winslow.staging.kindsignals.com

Account **Kind Health - Staging** (840448280926), us-east-2, synthetic patient data only. Nothing has been
applied. The first `apply` happens only after Jamil approves it in GitHub (see "How a deploy runs").

## What Claude needs (permissions)

No AWS keys, in chat or anywhere else. Deploys run in GitHub Actions, which assumes the
`kind-terraform-deployer` role through GitHub's OIDC sign-in. The role can only be assumed from two
GitHub environments of `jadamsnj/herald-health`:

- `kind-staging-plan`: shows what would change. It needs no approval.
- `kind-staging`: applies the change, and only after you approve the run in GitHub.

The role's permissions are in `deploy/iam/` as three policies, each kept small enough for IAM:

| Policy | Allows |
|---|---|
| `kind-deployer-network-compute` | The VPC, subnets, NAT and security groups, all limited to us-east-2. Load balancers, target groups and the firewall named `herald-*`. The certificate. Records in the **staging.kindsignals.com zone only**; the main kindsignals.com zone can't be touched. The private service DNS, the `herald-*` ECS cluster and services, alarms, alert topic, image repositories, and SES domain verification. |
| `kind-deployer-data-identity` | The `herald-*` database. KMS keys tagged as Terraform's own. `herald/*` secrets: the role can write their values but can't read them back, except the DATABASE_URL it generates. The staff sign-in pool, `herald-*` buckets, the state bucket and lock table, and `/herald/*` log groups. |
| `kind-deployer-iam-state` | Creates `herald-*` roles only when they carry the `herald-workload-boundary` ceiling. Passes roles only to ECS tasks and VPC flow logs. It can never remove that ceiling or change its own role. |

`herald-workload-boundary` is the most any app role can ever do:

- Pull Herald images.
- Write Herald logs.
- Read `herald/*` secrets.
- Use the lab bucket and staff sign-in admin calls.
- Send email through SES.
- Call Bedrock.

Each role's own policy is narrower than this ceiling.

## Founder-side steps (about 20 minutes)

1. **AWS CloudShell** (us-east-2, signed in as an account administrator):
   ```
   git clone https://github.com/jadamsnj/herald-health && cd herald-health && git checkout claude/project-thread-8izta3
   ZONE_ID=$(aws route53 list-hosted-zones-by-name --dns-name staging.kindsignals.com --query 'HostedZones[0].Id' --output text | cut -d/ -f3)
   ZONE_ID=$ZONE_ID bash deploy/iam/bootstrap_account.sh
   ```
   This creates the boundary, the deployer policies and role, the Terraform state bucket and lock table,
   and GitHub's identity provider. It stops if the account isn't 840448280926, and it prints only names.
2. **GitHub, in the repository's Settings:**
   - **Environments:** create `kind-staging-plan` with no rules. Create `kind-staging` with yourself as a
     required reviewer, and limit both to the branch `claude/project-thread-8izta3` for now.
   - **Variables > Actions:** add `AWS_DEPLOY_ROLE_ARN = arn:aws:iam::840448280926:role/kind-terraform-deployer`.
3. **An alarm inbox.** Send me an ops email address for alarms, or leave alarms off for staging.
4. **Your go-ahead to apply.** After that, I push a commit marked `[deploy-staging]`. The plan job posts
   what it will create, and the run then waits for you to press "Approve" in GitHub.
5. **After the first deploy:**
   - Request SES production access in the SES console. Until then, email reaches only addresses you
     verify there, which is fine for testing.
   - Create the first admin: Cognito, pool `herald-clinic-winslow-staging`, create user, group
     `winslow-admins`, `custom:clinic_id = clinic_winslow_staging`. I can script this as well.
   - Then follow docs/real-device-test.md, with a synthetic patient.

Later, not needed for the first deploy:

- Bedrock model access, once we turn the assistant on.
- A Telnyx account and BAA, for texts.
- The WHOOP developer app and an Open Wearables image (phase 2).
- Dexcom.

## How a deploy runs (`.github/workflows/deploy-staging.yml`)

1. **Plan, with no approval.** Plans the shared stack (image repositories and the push role) and the
   clinic network, then posts the summary on the run page.
2. **Apply, after your approval.** In order, it:
   1. Applies the shared stack.
   2. Builds and pushes the API and web images (`sha-<commit>`).
   3. Applies the clinic network.
   4. Generates the app keys straight into Secrets Manager. The values are never printed or stored.
   5. Creates the app's own database login.
   6. Runs the migrations and provisions the clinic record.
   7. Restarts the services and checks `https://winslow.staging.kindsignals.com/healthz`.

Terraform creates no hosted zones. It adds only these records to the existing staging.kindsignals.com zone:

- The site record for `winslow.staging.kindsignals.com`.
- Its certificate validation record.
- Three DKIM records for email.

## Estimated monthly cost (staging, us-east-2, on-demand list prices)

| Item | Size | $/month |
|---|---|---|
| Containers (Fargate) | API 0.5 vCPU/1 GB, scheduler 0.5/1, web 0.25/0.5, always on | 45 |
| Database (RDS PostgreSQL 16) | db.t4g.small, single-AZ, 20 GB gp3, 35-day backups | 25 |
| NAT gateway | 1, light traffic | 34 |
| Load balancer (ALB) | 1, low traffic | 20 |
| Public IPv4 addresses | 3 (ALB in 2 zones, NAT) at $0.005/hour | 11 |
| Firewall (WAF) | 1 web ACL, 2 rules | 7 |
| CloudWatch | logs (90 days), Container Insights, 7 alarms, flow logs | 10 |
| Secrets Manager | about 10 secrets | 4 |
| KMS, Route 53 private DNS, S3, ECR, lock table, SNS, SES, Cognito Plus for a few staff | | 4 |
| **Total** | | **about $160 (range $150 to $185)** |

- **Rates used:**
  - Fargate: $0.04048 per vCPU-hour and $0.004445 per GB-hour.
  - db.t4g.small: about $23 a month.
  - NAT: $0.045 per hour plus $0.045 per GB.
  - ALB: $0.0225 per hour plus $0.008 per LCU-hour.
- **Bedrock** is usage-based and off for now.
- **The two existing hosted zones** (about $1 a month) are already on your bill.
- **Phase 2 (Open Wearables for WHOOP):** about $20 to $45 more. That covers one more container, and
  probably a db.t4g.medium.
- **A production clinic:** about $300 a month. That is Multi-AZ db.t4g.medium, two API and two web
  containers, Open Wearables, and logs kept six years.
- **Ways to cut staging:**
  - Turn off Container Insights (about $7 less).
  - Scale the services to zero overnight.
  - Run `terraform destroy` between test rounds. Staging has deletion protection off for this.

Check against the AWS Pricing Calculator before you commit. Prices here are list prices, and data
transfer depends on use.
