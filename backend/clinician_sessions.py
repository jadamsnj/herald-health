"""Server-side Cognito refresh-token sessions and 3-tier clinic RBAC."""
import base64
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import ClinicianSession, get_db

COOKIE_NAME = "herald_staff_session"
REFRESH_LEAD_SECONDS = 300
MAX_SHIFT_HOURS = 12

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "coordinator": {"rounds:read", "outreach:write", "invites:write"},
    "clinician": {
        "rounds:read", "outreach:write", "invites:write",
        "plans:write", "spot:write", "assistant:read",
    },
    "admin": {
        "rounds:read", "outreach:write", "invites:write",
        "plans:write", "spot:write", "assistant:read",
        "exports:download", "ops:manage",
    },
}


def _session_fernet() -> Fernet:
    secret = os.getenv("WINSLOW_SESSION_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "WINSLOW_SESSION_SECRET must be at least 32 characters.")
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(derived_key)


def resolve_role_from_groups(groups: Iterable[str]) -> str | None:
    group_set = {g.strip().lower() for g in groups}
    if "winslow-admins" in group_set:
        return "admin"
    if "winslow-physicians" in group_set or "winslow-clinicians" in group_set:
        return "clinician"
    if "winslow-coordinators" in group_set:
        return "coordinator"
    return None


async def create_staff_session(
    db: AsyncSession,
    *,
    claims: dict,
    refresh_token: str | None,
    id_token_exp_epoch: int,
) -> str:
    expected_clinic = os.getenv("WINSLOW_CLINIC_ID", "clinic_sj_sports_med")
    if claims.get("custom:clinic_id") != expected_clinic:
        raise HTTPException(403, "Account clinic attribute does not match this deployment.")

    role = resolve_role_from_groups(claims.get("cognito:groups") or [])
    if role is None:
        raise HTTPException(403, "Account is not in an authorized Herald Health Cognito group.")

    raw_cookie = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_cookie.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    enc_refresh = _session_fernet().encrypt(refresh_token.encode()).decode() if refresh_token else None

    db.add(
        ClinicianSession(
            token_hash=token_hash,
            clinician_id=str(claims["sub"]),
            clinician_name=str(claims.get("name") or claims.get("cognito:username") or claims["sub"]),
            clinic_id=expected_clinic,
            role=role,
            encrypted_refresh_token=enc_refresh,
            access_expires_at=datetime.fromtimestamp(id_token_exp_epoch, tz=timezone.utc),
            shift_expires_at=now + timedelta(hours=MAX_SHIFT_HOURS),
        )
    )
    return raw_cookie


async def refresh_cognito_session_if_needed(
    db: AsyncSession,
    sess: ClinicianSession,
    verify_id_token_fn: Callable[[str], dict],
) -> None:
    now = datetime.now(timezone.utc)
    if sess.revoked_at or now >= sess.shift_expires_at:
        raise HTTPException(401, "Clinician shift session expired. Please sign in again.")

    if now + timedelta(seconds=REFRESH_LEAD_SECONDS) < sess.access_expires_at:
        return

    if not sess.encrypted_refresh_token:
        raise HTTPException(401, "Session expired and no refresh token is available.")

    domain = os.environ["COGNITO_DOMAIN"].rstrip("/")
    client_id = os.environ["COGNITO_CLIENT_ID"]
    refresh_token = _session_fernet().decrypt(sess.encrypted_refresh_token.encode()).decode()

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{domain}/oauth2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": refresh_token,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    if resp.status_code != 200:
        sess.revoked_at = now
        raise HTTPException(401, "Cognito session could not be refreshed. Please sign in again.")

    tokens = resp.json()
    claims = verify_id_token_fn(tokens["id_token"])
    role = resolve_role_from_groups(claims.get("cognito:groups") or [])
    if role is None or claims.get("custom:clinic_id") != sess.clinic_id:
        sess.revoked_at = now
        raise HTTPException(403, "Clinician permissions were revoked.")

    sess.role = role
    sess.access_expires_at = datetime.fromtimestamp(int(claims["exp"]), tz=timezone.utc)
    if tokens.get("refresh_token"):
        sess.encrypted_refresh_token = _session_fernet().encrypt(tokens["refresh_token"].encode()).decode()


def require_permission(permission: str, require_operator_fn: Callable[[Request], dict]):
    async def _dependency(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
        if os.getenv("WINSLOW_AUTH_MODE", "demo") != "cognito":
            staff = require_operator_fn(request)
            role = staff.get("role") or os.getenv("WINSLOW_DEMO_ROLE", "admin")
            if permission not in ROLE_PERMISSIONS.get(role, set()):
                raise HTTPException(403, f"Role '{role}' lacks '{permission}' permission.")
            return {**staff, "role": role}

        raw_cookie = request.cookies.get(COOKIE_NAME)
        if not raw_cookie:
            raise HTTPException(401, "Authentication required.")
        token_hash = hashlib.sha256(raw_cookie.encode()).hexdigest()
        sess = await db.scalar(
            select(ClinicianSession).where(ClinicianSession.token_hash == token_hash).with_for_update()
        )
        if not sess:
            raise HTTPException(401, "Invalid clinician session.")

        from workspace_auth import verify_cognito_id_token
        await refresh_cognito_session_if_needed(db, sess, verify_cognito_id_token)

        if permission not in ROLE_PERMISSIONS.get(sess.role, set()):
            raise HTTPException(403, f"Role '{sess.role}' lacks '{permission}' permission.")

        return {
            "clinician_id": sess.clinician_id,
            "clinician_name": sess.clinician_name,
            "name": sess.clinician_name,
            "clinic_id": sess.clinic_id,
            "role": sess.role,
        }

    return _dependency
