"""Clinic networks, set up by the Herald team.

Each clinic gets its own network: its own deployment, database, Cognito user pool, Open Wearables
tenant and web address, so one clinic's patients can never appear in another's workspace. The
``clinic_profiles`` row inside that network holds what the clinic sees and the few settings the
Herald team customizes per clinic (name, colour, logo, time zone, enabled devices, BP thresholds).

``provision_clinic.py`` creates the row and the settings file for a new network. Clinic admins can
then adjust branding and thresholds at ``/api/v1/admin/clinic``. Admins also read the access log and
the security readiness checks here."""
import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bp_alerts import URGENT_FLOOR, AlertConfig
from hipaa import readiness
from models import AuditEvent, ClinicProfile, get_db
from workspace_auth import clinic_id, require_operator

router = APIRouter(tags=["Clinic administration"])

CLINIC_ID = re.compile(r"^clinic_[a-z0-9_]{3,56}$")
PROVIDER = re.compile(r"^[a-z][a-z0-9_-]{1,36}$")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
# Sensible bounds so a typo cannot switch alerts off.
BP_BOUNDS = {
    "urgent_systolic": (URGENT_FLOOR[0], 220), "urgent_diastolic": (URGENT_FLOOR[1], 140), "trend_window_days": (7, 28),
    "trend_min_days": (3, 21), "elevated_mean_systolic": (115, 160), "elevated_mean_diastolic": (70, 100),
    "rising_slope_mmhg_per_day": (0.1, 5), "rising_half_delta_mmhg": (2, 30),
    "goal_systolic": (110, 150), "goal_diastolic": (65, 95),
}


def require_admin(request: Request) -> dict:
    staff = require_operator(request)
    if staff.get("role") != "admin":
        raise HTTPException(403, "Clinic administrators only.")
    return staff


def validate_bp_config(values: dict) -> dict:
    unknown = set(values) - set(AlertConfig.__dataclass_fields__)
    if unknown:
        raise ValueError(f"Unknown BP alert settings: {', '.join(sorted(unknown))}")
    for key, value in values.items():
        low, high = BP_BOUNDS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
    return values


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Use an IANA time zone such as America/New_York.") from error
    return value


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    display_name: str | None = Field(None, min_length=2, max_length=160)
    short_name: str | None = Field(None, min_length=2, max_length=40)
    accent_color: str | None = Field(None, pattern=COLOR.pattern)
    logo_url: str | None = Field(None, max_length=500, pattern=r"^https://")
    support_phone_e164: str | None = Field(None, pattern=r"^\+[1-9]\d{7,14}$")
    timezone: str | None = None
    enabled_providers: list[str] | None = Field(None, max_length=30)
    bp_alert_config: dict | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value):
        return value if value is None else validate_timezone(value)

    @field_validator("enabled_providers")
    @classmethod
    def _providers(cls, value):
        if value is not None and not all(PROVIDER.match(p) for p in value):
            raise ValueError("Provider ids are lowercase slugs such as apple or whoop.")
        return value

    @field_validator("bp_alert_config")
    @classmethod
    def _bp(cls, value):
        return value if value is None else validate_bp_config(value)


def public_profile(profile: ClinicProfile | None) -> dict:
    if not profile:
        return {"clinic_id": clinic_id(), "display_name": os.getenv("WINSLOW_CLINIC_NAME", "Clinic workspace"),
                "short_name": os.getenv("WINSLOW_CLINIC_NAME", "Clinic"), "accent_color": "#1d4ed8",
                "logo_url": None, "support_phone_e164": None, "provisioned": False}
    return {"clinic_id": profile.clinic_id, "display_name": profile.display_name, "short_name": profile.short_name,
            "accent_color": profile.accent_color, "logo_url": profile.logo_url,
            "support_phone_e164": profile.support_phone_e164, "provisioned": True}


def full_profile(profile: ClinicProfile) -> dict:
    return {**public_profile(profile), "timezone": profile.timezone, "public_url": profile.public_url,
            "plan": profile.plan, "status": profile.status, "enabled_providers": profile.enabled_providers or [],
            "bp_alert_config": profile.bp_alert_config or {}, "created_by": profile.created_by,
            "created_at": profile.created_at, "updated_at": profile.updated_at}


async def allowed_providers(db) -> set[str] | None:
    """None means every provider Open Wearables offers is allowed."""
    profile = await db.get(ClinicProfile, clinic_id())
    return set(profile.enabled_providers) if profile and profile.enabled_providers else None


async def provision(db, *, clinic: str, display_name: str, short_name: str, tz: str, public_url: str,
                    created_by: str, providers=(), accent_color="#1d4ed8", logo_url=None,
                    support_phone_e164=None, bp_alert_config=None, plan="study_monthly_100", update=False):
    if not CLINIC_ID.match(clinic):
        raise ValueError("Clinic id must look like clinic_riverside_pc (lowercase, digits, underscores).")
    if not public_url.startswith("https://") and "localhost" not in public_url:
        raise ValueError("The clinic's web address must use https.")
    validate_timezone(tz)
    validate_bp_config(bp_alert_config or {})
    if not COLOR.match(accent_color):
        raise ValueError("Accent colour must look like #1d4ed8.")
    bad = [p for p in providers if not PROVIDER.match(p)]
    if bad:
        raise ValueError(f"Invalid provider ids: {bad}")
    now = datetime.now(timezone.utc)
    profile = await db.get(ClinicProfile, clinic, with_for_update=True)
    if profile and not update:
        raise ValueError(f"{clinic} is already provisioned. Pass --update to change it.")
    if not profile:
        profile = ClinicProfile(clinic_id=clinic, created_by=created_by, created_at=now)
        db.add(profile)
    profile.display_name, profile.short_name, profile.timezone = display_name, short_name, tz
    profile.public_url, profile.accent_color, profile.logo_url = public_url.rstrip("/"), accent_color, logo_url
    profile.support_phone_e164, profile.enabled_providers = support_phone_e164, list(providers)
    profile.bp_alert_config, profile.plan, profile.status, profile.updated_at = bp_alert_config or {}, plan, "active", now
    await db.flush()
    return profile


# ---------- API ----------

@router.get("/api/v1/clinic/branding")
async def branding(db: AsyncSession = Depends(get_db)):
    """Public: the sign-in and portal pages show the clinic's name and colour before anyone signs in."""
    return public_profile(await db.get(ClinicProfile, clinic_id()))


@router.get("/api/v1/admin/clinic")
async def get_clinic(request: Request, db: AsyncSession = Depends(get_db)):
    require_admin(request)
    profile = await db.get(ClinicProfile, clinic_id())
    if not profile:
        raise HTTPException(404, "This clinic network has not been provisioned. Run provision_clinic.py.")
    return full_profile(profile)


@router.put("/api/v1/admin/clinic")
async def update_clinic(payload: ProfileUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    require_admin(request)
    profile = await db.get(ClinicProfile, clinic_id(), with_for_update=True)
    if not profile:
        raise HTTPException(404, "This clinic network has not been provisioned. Run provision_clinic.py.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    profile.updated_at = datetime.now(timezone.utc)
    return full_profile(profile)


@router.get("/api/v1/admin/audit")
async def access_log(request: Request, patient_id: str | None = None, actor_id: str | None = None,
                     since: datetime | None = None, limit: int = 200, db: AsyncSession = Depends(get_db)):
    """Who accessed what. Filter by patient for an accounting of access, or by staff member."""
    require_admin(request)
    if not 1 <= limit <= 1000:
        raise HTTPException(422, "Choose a limit between 1 and 1000.")
    query = select(AuditEvent).where(AuditEvent.clinic_id == clinic_id())
    if patient_id:
        query = query.where(AuditEvent.patient_id == patient_id)
    if actor_id:
        query = query.where(AuditEvent.actor_id == actor_id)
    if since:
        query = query.where(AuditEvent.at >= since)
    rows = (await db.scalars(query.order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(limit))).all()
    return {"events": [{"at": e.at, "actor_type": e.actor_type, "actor_id": e.actor_id, "actor_role": e.actor_role,
                        "method": e.method, "route": e.route, "patient_id": e.patient_id,
                        "status_code": e.status_code, "request_id": e.request_id} for e in rows]}


@router.get("/api/v1/admin/security-posture")
async def security_posture(request: Request):
    require_admin(request)
    checks = readiness()
    return {"ready": not any(not c["ok"] and c["severity"] == "required" for c in checks), "checks": checks}
