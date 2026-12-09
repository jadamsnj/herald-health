"""Herald team tool: set up a new clinic network.

    python provision_clinic.py --clinic-id clinic_riverside_pc --name "Riverside Primary Care" \
        --short-name Riverside --timezone America/New_York --url https://riverside.heraldhealth.com \
        --providers apple,whoop --operator jamil --out ../deploy/clinics

It runs against the new clinic's own database (DATABASE_URL), creates the schema and the clinic
profile, and writes ``<out>/<clinic_id>/clinic.env`` with every non-secret setting plus the names of
the secrets to create in AWS Secrets Manager. It never generates, prints or stores a secret.
Follow docs/deploy-runbook.md for the rest (Cognito pool, Open Wearables tenant, DNS, first admin)."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

SECRETS = {
    "WINSLOW_SESSION_SECRET": "64 random characters (openssl rand -base64 48)",
    "WINSLOW_JOB_TOKEN": "64 random characters (openssl rand -base64 48)",
    "WINSLOW_DELIVERY_KEY": "Fernet key (python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')",
    "DATABASE_URL": "postgresql+asyncpg://herald_app:<password>@<rds-endpoint>:5432/herald?ssl=require",
    "OPEN_WEARABLES_API_KEY": "from this clinic's Open Wearables tenant",
    "OPEN_WEARABLES_WEBHOOK_SECRET": "whsec_... from the Open Wearables webhook endpoint",
    "OPEN_WEARABLES_SDK_APP_SECRET": "from the Open Wearables SDK app (Apple Health / Health Connect)",
    "TELNYX_API_KEY": "Telnyx key for this clinic's messaging profile",
}


def env_file(args, providers) -> str:
    lines = [
        f"# Herald Health clinic network: {args.name} ({args.clinic_id})",
        "# Non-secret settings. Secrets live in AWS Secrets Manager under the names listed below.",
        "WINSLOW_ENV=production",
        "WINSLOW_AUTH_MODE=cognito",
        f"WINSLOW_CLINIC_ID={args.clinic_id}",
        f"WINSLOW_CLINIC_NAME={args.name}",
        f"WINSLOW_TIMEZONE={args.timezone}",
        f"WINSLOW_PUBLIC_URL={args.url.rstrip('/')}",
        "WINSLOW_SCHEDULER_ENABLED=true",
        "WINSLOW_AUDIT_LOG=true",
        "WINSLOW_DB_TLS=enforced",
        "# Set to true only once the RDS instance and its snapshots are encrypted with KMS:",
        "WINSLOW_DB_ENCRYPTED_AT_REST=false",
        "# Set to true only after the AWS BAA is accepted in AWS Artifact:",
        "WINSLOW_AWS_BAA_SIGNED=false",
        "WINSLOW_CONSENT_FILE=/app/consent/consent-v1.md",
        f"WINSLOW_MOBILE_PROVIDERS={','.join(p for p in providers if p in {'apple', 'google', 'samsung'})}",
        "AWS_REGION=us-east-2",
        "COGNITO_ISSUER=https://cognito-idp.us-east-2.amazonaws.com/<user-pool-id>",
        "COGNITO_CLIENT_ID=<app-client-id>",
        "COGNITO_DOMAIN=https://<prefix>.auth.us-east-2.amazoncognito.com",
        "OPEN_WEARABLES_URL=https://<clinic-open-wearables-host>",
        "OPEN_WEARABLES_SDK_APP_ID=<sdk-app-id>",
        "WINSLOW_EMAIL_FROM=worklist@<verified-ses-domain>",
        "BEDROCK_PORTAL_MODEL_ID=",
        "",
        "# Secrets to create (aws secretsmanager create-secret --name herald/<clinic_id>/<NAME> ...):",
    ]
    lines += [f"#   herald/{args.clinic_id}/{name}: {hint}" for name, hint in SECRETS.items()]
    lines += ["", f"NEXT_PUBLIC_CLINIC_NAME={args.name}  # web build fallback; the live name comes from the API", ""]
    return "\n".join(lines)


async def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clinic-id", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--short-name")
    parser.add_argument("--timezone", default="America/New_York")
    parser.add_argument("--url", required=True, help="https origin patients and staff will use")
    parser.add_argument("--providers", default="apple,whoop", help="comma-separated device ids to offer")
    parser.add_argument("--accent", default="#1d4ed8")
    parser.add_argument("--logo-url")
    parser.add_argument("--support-phone")
    parser.add_argument("--bp-config", default="{}", help='JSON overrides, e.g. {"urgent_systolic": 175}')
    parser.add_argument("--operator", required=True, help="Herald team member doing the setup")
    parser.add_argument("--out", default="deploy/clinics")
    parser.add_argument("--update", action="store_true", help="change an existing clinic network")
    parser.add_argument("--env-only", action="store_true", help="write clinic.env without touching a database")
    args = parser.parse_args(argv)
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]

    if not args.env_only:
        from clinic_admin import provision
        from models import Base, SessionLocal, engine
        from upgrade_v274 import upgrade
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await upgrade()
        try:
            async with SessionLocal.begin() as db:
                await provision(db, clinic=args.clinic_id, display_name=args.name,
                                short_name=args.short_name or args.name.split()[0], tz=args.timezone,
                                public_url=args.url, created_by=args.operator, providers=providers,
                                accent_color=args.accent, logo_url=args.logo_url,
                                support_phone_e164=args.support_phone, bp_alert_config=json.loads(args.bp_config),
                                update=args.update)
        except ValueError as error:
            print(f"Not provisioned: {error}", file=sys.stderr)
            return 2
        finally:
            await engine.dispose()

    target = Path(args.out) / args.clinic_id
    target.mkdir(parents=True, exist_ok=True)
    (target / "clinic.env").write_text(env_file(args, providers))
    print(f"Clinic network {args.clinic_id} ready. Settings: {target / 'clinic.env'}")
    print("Next: docs/deploy-runbook.md, section 'New clinic network'.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
