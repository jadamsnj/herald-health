"""In-app staff management for clinic admins: invite, change role, deactivate and reactivate staff.

Sign-in stays in the clinic's Cognito user pool (MFA, password rules). When COGNITO_USER_POOL_ID is set,
every change here is made in Cognito first and then recorded in Herald:
- invite: AdminCreateUser (Cognito emails a temporary password) and AdminAddUserToGroup
- role change: move between the winslow-admins / winslow-clinicians / winslow-coordinators groups
- deactivate: AdminDisableUser and AdminUserGlobalSignOut; Herald also refuses that person's current
  session at once, without waiting for the 1-hour token to expire
Without a pool (demo mode) the staff list is kept in Herald only.

Each staff member also has a duty role that decides who gets which alerts (clinician, care coordinator,
on call). It is stored as their notification subscription, which the 7 AM worklist and BP alerts use.
Safety rails: an admin can't deactivate or demote themselves, and a clinic always keeps one active admin."""
import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from clinic_admin import require_admin
from models import DigestSubscription, SessionLocal, StaffMember, get_db
from workspace_auth import clinic_id, require_operator

router = APIRouter(tags=["Staff"])

GROUPS = {"admin": "winslow-admins", "clinician": "winslow-clinicians", "coordinator": "winslow-coordinators"}
ROLE_LABELS = {"admin": "Admin", "clinician": "Clinician", "coordinator": "Care coordinator"}
DUTY_LABELS = {"clinician": "Clinician (daily worklist)", "care_coordinator": "Care coordinator (BP trend pings)",
               "on_call": "On call (urgent pages)"}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE = re.compile(r"^\+[1-9]\d{7,14}$")


def pool_id() -> Optional[str]:
    return os.getenv("COGNITO_USER_POOL_ID") or None


def cognito_client():
    import boto3
    pool = pool_id()
    return boto3.client("cognito-idp", region_name=os.getenv("AWS_REGION") or pool.split("_", 1)[0])


async def _cognito(method: str, **kwargs):
    from botocore.exceptions import BotoCoreError, ClientError
    client = cognito_client()
    try:
        return await asyncio.to_thread(getattr(client, method), UserPoolId=pool_id(), **kwargs)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        if code == "UsernameExistsException":
            raise HTTPException(409, "Someone with this email already has a sign-in for this clinic.") from error
        if code == "UserNotFoundException":
            raise HTTPException(404, "This person's sign-in was not found in the clinic's user pool.") from error
        raise HTTPException(502, f"The sign-in service refused the change ({code or 'error'}). Try again.") from error
    except BotoCoreError as error:
        raise HTTPException(502, "The sign-in service couldn't be reached. Try again.") from error


async def is_deactivated(clinician_id: str) -> bool:
    async with SessionLocal() as db:
        return bool(await db.scalar(select(StaffMember.id).where(
            StaffMember.clinic_id == clinic_id(), StaffMember.clinician_id == clinician_id,
            StaffMember.status == "deactivated")))


def _now():
    return datetime.now(timezone.utc)


def _out(m: StaffMember, duty: Optional[str]):
    return {"id": m.id, "clinician_id": m.clinician_id, "name": m.name, "email": m.email, "phone_e164": m.phone_e164,
            "role": m.role, "role_label": ROLE_LABELS[m.role], "duty_role": duty, "duty_label": DUTY_LABELS.get(duty or ""),
            "status": m.status, "invited_by_name": m.invited_by_name, "created_at": m.created_at.isoformat(),
            "updated_at": m.updated_at.isoformat()}


async def _duties(db, clinic):
    return {s.clinician_id: s.role for s in (await db.scalars(select(DigestSubscription).where(
        DigestSubscription.clinic_id == clinic))).all()}


async def _member(db, staff_id, clinic) -> StaffMember:
    m = await db.get(StaffMember, staff_id, with_for_update=True)
    if not m or m.clinic_id != clinic:
        raise HTTPException(404, "Staff member not found.")
    return m


async def _set_duty(db, m: StaffMember, duty: str):
    sub = await db.get(DigestSubscription, m.clinician_id)
    if not sub:
        sub = DigestSubscription(clinician_id=m.clinician_id, clinic_id=m.clinic_id, channels=["web"],
                                 email=m.email, sms_only_when_action_required=True)
        db.add(sub)
    sub.role, sub.updated_at = duty, _now()
    if m.phone_e164 and not sub.phone_e164:
        sub.phone_e164 = m.phone_e164


async def _other_active_admins(db, clinic, exclude_id) -> int:
    return await db.scalar(select(func.count()).select_from(StaffMember).where(
        StaffMember.clinic_id == clinic, StaffMember.role == "admin", StaffMember.status != "deactivated",
        StaffMember.id != exclude_id))


@router.get("/api/v1/admin/staff")
async def list_staff(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    rows = (await db.scalars(select(StaffMember).where(StaffMember.clinic_id == staff["clinic_id"])
                             .order_by(StaffMember.status == "deactivated", StaffMember.name))).all()
    duties = await _duties(db, staff["clinic_id"])
    return {"staff": [_out(m, duties.get(m.clinician_id)) for m in rows], "sign_in": "cognito" if pool_id() else "local",
            "roles": ROLE_LABELS, "duty_roles": DUTY_LABELS}


@router.get("/api/v1/doctor/staff")
async def staff_directory(request: Request, db: AsyncSession = Depends(get_db)):
    """Active staff names, for assigning tasks and choosing a clinician. Any staff member can read it."""
    staff = require_operator(request)
    rows = (await db.scalars(select(StaffMember).where(StaffMember.clinic_id == staff["clinic_id"],
                                                       StaffMember.status != "deactivated")
                             .order_by(StaffMember.name))).all()
    return {"staff": [{"clinician_id": m.clinician_id, "name": m.name, "role": m.role} for m in rows]}


class InviteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(max_length=254)
    phone_e164: Optional[str] = None
    role: Literal["admin", "clinician", "coordinator"]
    duty_role: Literal["clinician", "care_coordinator", "on_call"] = "clinician"

    @field_validator("email")
    @classmethod
    def check_email(cls, value):
        if not EMAIL.match(value):
            raise ValueError("Enter a valid email address.")
        return value.lower()

    @field_validator("phone_e164")
    @classmethod
    def check_phone(cls, value):
        if value and not PHONE.match(value):
            raise ValueError("Enter the mobile number with country code, like +15555550123.")
        return value or None


@router.post("/api/v1/admin/staff", status_code=201)
async def invite(payload: InviteIn, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    clinic = admin["clinic_id"]
    if await db.scalar(select(StaffMember.id).where(StaffMember.clinic_id == clinic, StaffMember.email == payload.email)):
        raise HTTPException(409, "This person is already on your staff list.")
    if pool_id():
        attributes = [{"Name": "email", "Value": payload.email}, {"Name": "email_verified", "Value": "true"},
                      {"Name": "name", "Value": payload.name}, {"Name": "custom:clinic_id", "Value": clinic}]
        if payload.phone_e164:
            attributes.append({"Name": "phone_number", "Value": payload.phone_e164})
        created = await _cognito("admin_create_user", Username=payload.email, UserAttributes=attributes,
                                 DesiredDeliveryMediums=["EMAIL"])
        sub = next((a["Value"] for a in created["User"].get("Attributes", []) if a["Name"] == "sub"), None)
        if not sub:
            raise HTTPException(502, "The sign-in service didn't return an id for this person.")
        await _cognito("admin_add_user_to_group", Username=payload.email, GroupName=GROUPS[payload.role])
        clinician_id, status = sub, "invited"
    else:
        clinician_id, status = "staff_" + uuid.uuid4().hex[:12], "active"
    m = StaffMember(id=str(uuid.uuid4()), clinic_id=clinic, clinician_id=clinician_id, name=payload.name,
                    email=payload.email, phone_e164=payload.phone_e164, role=payload.role, status=status,
                    invited_by=admin["clinician_id"], invited_by_name=admin.get("name") or admin["clinician_id"],
                    created_at=_now(), updated_at=_now())
    db.add(m)
    await db.flush()
    await _set_duty(db, m, payload.duty_role)
    return {**_out(m, payload.duty_role),
            "message": f"{payload.name} will get an email with a temporary password." if pool_id()
            else f"{payload.name} was added."}


class UpdateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Optional[str] = Field(None, min_length=1, max_length=160)
    phone_e164: Optional[str] = None
    role: Optional[Literal["admin", "clinician", "coordinator"]] = None
    duty_role: Optional[Literal["clinician", "care_coordinator", "on_call"]] = None

    @field_validator("phone_e164")
    @classmethod
    def check_phone(cls, value):
        if value and not PHONE.match(value):
            raise ValueError("Enter the mobile number with country code, like +15555550123.")
        return value or None


@router.put("/api/v1/admin/staff/{staff_id}")
async def update(staff_id: str, payload: UpdateIn, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    m = await _member(db, staff_id, admin["clinic_id"])
    if payload.role and payload.role != m.role:
        if m.clinician_id == admin["clinician_id"]:
            raise HTTPException(409, "You can't change your own role. Ask another admin.")
        if m.role == "admin" and not await _other_active_admins(db, m.clinic_id, m.id):
            raise HTTPException(409, "Your clinic needs at least one admin. Make someone else an admin first.")
        if pool_id():
            await _cognito("admin_add_user_to_group", Username=m.email, GroupName=GROUPS[payload.role])
            await _cognito("admin_remove_user_from_group", Username=m.email, GroupName=GROUPS[m.role])
        m.role = payload.role
    if payload.name:
        m.name = payload.name
    if "phone_e164" in payload.model_fields_set:
        m.phone_e164 = payload.phone_e164
    if payload.duty_role:
        await _set_duty(db, m, payload.duty_role)
    m.updated_at = _now()
    return _out(m, (await _duties(db, m.clinic_id)).get(m.clinician_id))


@router.post("/api/v1/admin/staff/{staff_id}/deactivate")
async def deactivate(staff_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Turns off sign-in at once and stops alerts and worklists to this person. Their notes and history stay."""
    admin = require_admin(request)
    m = await _member(db, staff_id, admin["clinic_id"])
    if m.clinician_id == admin["clinician_id"]:
        raise HTTPException(409, "You can't deactivate yourself. Ask another admin.")
    if m.role == "admin" and not await _other_active_admins(db, m.clinic_id, m.id):
        raise HTTPException(409, "Your clinic needs at least one admin.")
    if pool_id():
        await _cognito("admin_disable_user", Username=m.email)
        await _cognito("admin_user_global_sign_out", Username=m.email)
    m.status, m.updated_at = "deactivated", _now()
    sub = await db.get(DigestSubscription, m.clinician_id)
    if sub:
        await db.delete(sub)
    return _out(m, None)


@router.post("/api/v1/admin/staff/{staff_id}/reactivate")
async def reactivate(staff_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    m = await _member(db, staff_id, admin["clinic_id"])
    if m.status != "deactivated":
        raise HTTPException(409, "This person is already active.")
    if pool_id():
        await _cognito("admin_enable_user", Username=m.email)
    m.status, m.updated_at = "active", _now()
    await _set_duty(db, m, "clinician")
    return _out(m, "clinician")


@router.post("/api/v1/admin/staff/{staff_id}/resend-invite")
async def resend_invite(staff_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    m = await _member(db, staff_id, admin["clinic_id"])
    if not pool_id():
        raise HTTPException(409, "Invitations are emailed only when the clinic's sign-in service is set up.")
    if m.status != "invited":
        raise HTTPException(409, "This person has already signed in.")
    await _cognito("admin_create_user", Username=m.email, MessageAction="RESEND", DesiredDeliveryMediums=["EMAIL"])
    return {"status": "sent"}


async def mark_signed_in(clinician_id: str):
    """Called after a successful staff sign-in: an invited person becomes active."""
    async with SessionLocal.begin() as db:
        m = await db.scalar(select(StaffMember).where(StaffMember.clinic_id == clinic_id(),
                                                      StaffMember.clinician_id == clinician_id,
                                                      StaffMember.status == "invited"))
        if m:
            m.status, m.updated_at = "active", _now()
