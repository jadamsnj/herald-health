"""HIPAA-ready safeguards that live in the application:

- An append-only access log (``audit_events``) of every API call that can touch patient data: who
  (staff, patient, Companion phone, job or webhook), which route template, which patient, and the
  result. It never stores bodies, readings, names or query strings.
- Shared fixed-window rate limits for actions that cost money or could be abused (sign-in texts,
  AI questions).
- A readiness check of the security settings a production clinic network must have. It runs at
  start-up (blocking start when WINSLOW_ENV=production), from the command line, and at
  ``/api/v1/admin/security-posture``.

Infrastructure controls (encrypted RDS and backups, TLS at the load balancer, KMS keys, CloudTrail,
the AWS BAA) are attested through settings and covered in docs/deploy-runbook.md."""
import hashlib
import logging
import os
import stat
import sys
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert

log = logging.getLogger("herald.audit")

AUDITED_PREFIXES = ("/api/v1/", "/auth/")
UNAUDITED = {"/api/v1/clinic/branding"}


def demo() -> bool:
    return os.getenv("WINSLOW_AUTH_MODE", "demo") == "demo"


def audit_enabled() -> bool:
    return os.getenv("WINSLOW_AUDIT_LOG", "false" if demo() else "true") == "true"


def baa_signed() -> bool:
    return os.getenv("WINSLOW_AWS_BAA_SIGNED") == "true"


def phi_to_cloud_ai_allowed() -> bool:
    """Patient readings may go to Bedrock only in demo mode or once the AWS BAA is in place."""
    return demo() or baa_signed()


def client_ip(request) -> str:
    """Behind one AWS load balancer the last X-Forwarded-For entry is the one it added; earlier
    entries are whatever the caller sent."""
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    return forwarded[-1] if forwarded else (request.client.host if request.client else "")


def _ip_hash(request) -> str | None:
    ip = client_ip(request)
    if not ip:
        return None
    salt = os.getenv("WINSLOW_SESSION_SECRET", "")
    return hashlib.sha256((salt + ip).encode()).hexdigest()


def _actor(request, path):
    state = request.state
    staff = getattr(state, "staff", None)
    if staff:
        return "staff", staff.get("clinician_id"), staff.get("role")
    if getattr(state, "patient_id", None):
        return ("device" if path.startswith("/api/v1/mobile/") else "patient"), state.patient_id, None
    if path.startswith("/api/v1/jobs/"):
        return "job", None, None
    if path.startswith("/api/v1/webhooks/"):
        return "webhook", None, None
    return "anonymous", None, None


async def audit_middleware(request, call_next):
    path = request.url.path
    if not audit_enabled() or not path.startswith(AUDITED_PREFIXES) or path in UNAUDITED:
        return await call_next(request)
    request_id = str(uuid.uuid4())
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = request.scope.get("route")
        template = getattr(route, "path", None) or path
        params = request.scope.get("path_params") or {}
        actor_type, actor_id, role = _actor(request, path)
        patient_id = params.get("patient_id") or getattr(request.state, "patient_id", None)
        await write_audit(dict(
            at=datetime.now(timezone.utc), clinic_id=os.getenv("WINSLOW_CLINIC_ID", "clinic_sj_sports_med"),
            actor_type=actor_type, actor_id=actor_id, actor_role=role, method=request.method,
            route=template[:200], patient_id=patient_id, status_code=status,
            client_ip_hash=_ip_hash(request), request_id=request_id))


async def write_audit(values: dict):
    from models import AuditEvent, SessionLocal
    try:
        async with SessionLocal.begin() as db:
            await db.execute(insert(AuditEvent).values(**values))
    except Exception:  # never lose the record silently: it goes to the log stream instead
        log.exception("audit write failed; event=%s", {k: str(v) for k, v in values.items()})


# ---------- rate limits ----------

async def rate_limit(key: str, limit: int, window: timedelta, message: str):
    """Counts in its own transaction so a rejected request still counts."""
    from models import RateLimitBucket, SessionLocal
    seconds = int(window.total_seconds())
    now = datetime.now(timezone.utc)
    start = datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, timezone.utc)
    hashed = hashlib.sha256(key.encode()).hexdigest()
    async with SessionLocal.begin() as db:
        count = await db.scalar(insert(RateLimitBucket).values(key=hashed, window_start=start, count=1)
                                .on_conflict_do_update(index_elements=["key", "window_start"],
                                                       set_={"count": RateLimitBucket.count + 1})
                                .returning(RateLimitBucket.count))
    if count > limit:
        raise HTTPException(429, message, headers={"Retry-After": str(int((start + window - now).total_seconds()) + 1)})
    return count


def limit_setting(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


# ---------- security readiness ----------

def _check(name, ok, detail, severity="required"):
    return {"check": name, "ok": bool(ok), "detail": detail, "severity": severity}


def readiness() -> list[dict]:
    env = os.getenv
    db_url = env("DATABASE_URL", "")
    public = env("WINSLOW_PUBLIC_URL", "")
    checks = [
        _check("clinician sign-in", env("WINSLOW_AUTH_MODE") == "cognito",
               "WINSLOW_AUTH_MODE=cognito (demo mode injects a staff identity and must never hold real patients)."),
        _check("HTTPS origin", urlparse(public).scheme == "https", "WINSLOW_PUBLIC_URL is an https origin."),
        _check("session secret", len(env("WINSLOW_SESSION_SECRET", "")) >= 32, "WINSLOW_SESSION_SECRET has 32+ characters."),
        _check("job token", len(env("WINSLOW_JOB_TOKEN", "")) >= 32, "WINSLOW_JOB_TOKEN has 32+ characters."),
        _check("outbox encryption", _fernet_ok(env("WINSLOW_DELIVERY_KEY", "")),
               "WINSLOW_DELIVERY_KEY is a valid Fernet key (encrypts queued email and text)."),
        _check("database TLS", any(m in db_url for m in ("ssl=require", "ssl=verify-full", "sslmode=require", "sslmode=verify-full"))
               or env("WINSLOW_DB_TLS") == "enforced",
               "DATABASE_URL asks for TLS (ssl=require), or WINSLOW_DB_TLS=enforced when RDS forces SSL."),
        _check("database encrypted at rest", env("WINSLOW_DB_ENCRYPTED_AT_REST") == "true",
               "Attest WINSLOW_DB_ENCRYPTED_AT_REST=true once RDS storage and snapshots use a KMS key."),
        _check("default database password", "StrongPassword" not in db_url and "postgres:postgres@" not in db_url,
               "DATABASE_URL does not use a sample password."),
        _check("access log", audit_enabled(), "WINSLOW_AUDIT_LOG is on."),
        _check("AWS BAA", baa_signed(),
               "WINSLOW_AWS_BAA_SIGNED=true only after the AWS Business Associate Addendum is accepted. "
               "Until then the patient assistant and staff drafts stay on the offline explanation."),
        _check("text message vendor BAA", env("WINSLOW_SMS_BAA_SIGNED") == "true" or not env("TELNYX_API_KEY"),
               "WINSLOW_SMS_BAA_SIGNED=true once the SMS vendor signs a BAA (texts carry no readings, but do carry sign-in links).",
               "recommended"),
        _check("Open Wearables over HTTPS", not env("OPEN_WEARABLES_URL") or env("OPEN_WEARABLES_URL", "").startswith("https://"),
               "OPEN_WEARABLES_URL uses https."),
        _check("FHIR private key permissions", _key_private(env("FHIR_PRIVATE_KEY_PATH")),
               "FHIR_PRIVATE_KEY_PATH, when set, is readable only by the service user (chmod 600)."),
        _check("clinic id", bool(env("WINSLOW_CLINIC_ID")) and env("WINSLOW_CLINIC_ID") != "clinic_sj_sports_med",
               "WINSLOW_CLINIC_ID is set to this clinic network's own id.", "recommended"),
    ]
    return checks


def _fernet_ok(key: str) -> bool:
    try:
        from cryptography.fernet import Fernet
        Fernet(key.encode())
        return True
    except Exception:
        return False


def _key_private(path: str | None) -> bool:
    if not path:
        return True
    try:
        return not (os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO))
    except OSError:
        return False


def failures(checks=None) -> list[dict]:
    return [c for c in (checks or readiness()) if not c["ok"] and c["severity"] == "required"]


def enforce_on_startup():
    """Production refuses to start without its safeguards; other environments log what is missing."""
    missing = failures()
    if not missing:
        return
    names = ", ".join(c["check"] for c in missing)
    if os.getenv("WINSLOW_ENV") == "production":
        raise RuntimeError(f"Security readiness failed: {names}. Run `python hipaa.py` for details.")
    log.warning("Security readiness not met (fine for demo and staging): %s", names)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    results = readiness()
    for c in results:
        mark = "PASS" if c["ok"] else ("FAIL" if c["severity"] == "required" else "WARN")
        print(f"{mark:4}  {c['check']:<30} {c['detail']}")
    sys.exit(1 if failures(results) else 0)
