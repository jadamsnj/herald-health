"""Patient portal: patients see their own readings, read notes the clinic shares, and message the
clinic. A data assistant (Amazon Bedrock, with an offline fallback) explains the patient's own numbers
and drafts replies for staff. It never sends a clinical reply by itself and never diagnoses.

Returning patients sign in with a one-time link texted to the phone on file."""
import asyncio
import json
import os
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from preventive_metrics import bp_goal_for
from patient_language import ASSISTANT_LANGUAGE, LANGUAGES, lang_of, t
from models import (BPAlert, ClinicianNotification, ClinicNote, DailySummary, DigestSubscription, Patient,
                    PatientInvitation, PortalMessage, SpotObservation, WearableEnrollment, get_db)
from patient_access import PatientDB, patient_session, token_hash
from hipaa import client_ip, limit_setting, rate_limit
from workspace_auth import check_origin, clinic_id, public_url, require_operator

router = APIRouter(tags=["Patient portal"])
DISCLAIMER = ("This explains your own readings. It is not medical advice or a diagnosis. For urgent symptoms "
              "call 911. For questions about treatment, message your care team.")
ASSISTANT_SYSTEM = """You help a patient understand their own home health readings shared with their clinic.
Rules: Use only the numbers and dates in the JSON. Explain in plain language at an 8th-grade reading level.
Never diagnose, never suggest starting, stopping or changing medication, never give a treatment plan.
If a reading looks very high, or the patient mentions chest pain, trouble breathing, weakness, confusion or
vision changes, tell them to call 911 or their clinic now. Suggest questions they can ask their care team.
Keep it under 150 words."""
DRAFT_SYSTEM = """You draft a reply for a clinic staff member to review and edit before sending to a patient.
Rules: Use only the readings and messages in the JSON. Be warm, brief and plain. Do not diagnose or change
treatment; where a clinical decision is needed, say the care team will review and follow up.
Return only the draft text."""


def _zone():
    return ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))


def _now():
    return datetime.now(timezone.utc)


# ---------- the patient's own data ----------

async def patient_data(db, patient: Patient, days: int = 30):
    zone = _zone()
    today = datetime.now(zone).date()
    start = today - timedelta(days=days - 1)
    obs = (await db.scalars(select(SpotObservation).where(
        SpotObservation.patient_id == patient.id, SpotObservation.clinic_id == patient.clinic_id,
        SpotObservation.measured_at >= datetime.combine(start, time.min, zone))
        .order_by(SpotObservation.measured_at))).all()
    bp = [{"measured_at": o.measured_at.astimezone(zone).isoformat(), "systolic": o.observation["systolic"],
           "diastolic": o.observation["diastolic"], "source": o.observation.get("source", {}).get("provider")}
          for o in obs if o.observation.get("kind") == "blood_pressure"]
    weight = [{"measured_at": o.measured_at.astimezone(zone).isoformat(), "weight": o.observation["weight"],
               "unit": o.observation["unit"]} for o in obs if o.observation.get("kind") == "weight"]
    daily = (await db.scalars(select(DailySummary).where(
        DailySummary.patient_id == patient.id, DailySummary.summary_date >= start)
        .order_by(DailySummary.summary_date))).all()
    recovery = [{"date": d.summary_date.isoformat(), "resting_hr_bpm": d.rhr_bpm, "hrv_ms": d.hrv_rmssd_ms,
                 "sleep_minutes": d.total_sleep_minutes, "spo2_pct": d.spo2_mean_pct, "source": d.provider}
                for d in daily]
    last14 = [r for r in bp if r["measured_at"][:10] >= (today - timedelta(days=13)).isoformat()]
    baseline = [d for d in daily if d.summary_date >= today - timedelta(days=21)]
    summary = {
        "bp_average_14d": None if not last14 else {"systolic": round(mean(r["systolic"] for r in last14)),
                                                   "diastolic": round(mean(r["diastolic"] for r in last14)),
                                                   "readings": len(last14)},
        "resting_hr_average_21d": round(mean(v for v in (d.rhr_bpm for d in baseline) if v is not None), 1)
        if any(d.rhr_bpm is not None for d in baseline) else None,
    }
    return {"days": days, "through": today.isoformat(), "summary": summary, "blood_pressure": bp,
            "weight": weight, "recovery": recovery,
            "home": home_card(bp, today, (await bp_goal_for(db, patient.clinic_id, [patient]))[patient.id], lang_of(patient)),
            "language": lang_of(patient)}


def home_card(bp, today, goal=(130, 80), lang="en"):
    """The portal's first screen: one number (this week's BP average), the goal, one next step, and
    progress in days. Plain words, written for a 6th-grade reading level."""
    week_start = (today - timedelta(days=6)).isoformat()
    week = [r for r in bp if r["measured_at"][:10] >= week_start]
    days_done = len({r["measured_at"][:10] for r in week})
    measured_today = any(r["measured_at"][:10] == today.isoformat() for r in bp)
    average = None if not week else {"systolic": round(mean(r["systolic"] for r in week)),
                                     "diastolic": round(mean(r["diastolic"] for r in week))}
    at_goal = None if not average else average["systolic"] < goal[0] and average["diastolic"] < goal[1]
    very_high = [r for r in week if r["systolic"] >= 180 or r["diastolic"] >= 120]
    if not bp:
        step = t(lang, "home.first")
    elif not measured_today:
        step = t(lang, "home.today")
    elif days_done < 7:
        step = t(lang, "home.tomorrow")
    else:
        step = t(lang, "home.full_week")
    if not average:
        status = t(lang, "home.none")
    elif at_goal:
        status = t(lang, "home.at_goal")
    else:
        status = t(lang, "home.above")
    notice = t(lang, "home.very_high") if very_high else None
    return {"week_average": average, "goal": {"systolic": goal[0], "diastolic": goal[1]}, "at_goal": at_goal,
            "days_measured": days_done, "days_in_week": 7, "status": status, "next_step": step, "alert_notice": notice}


class LanguageIn(BaseModel):
    language: str = Field(pattern="^(en|es)$")


@router.put("/api/v1/patient/language")
async def set_my_language(payload: LanguageIn, db: PatientDB, patient=Depends(patient_session)):
    """The patient picks English or Spanish for the portal, texts and questionnaires."""
    patient.preferred_language = payload.language
    return {"language": payload.language}


@router.put("/api/v1/doctor/patients/{patient_id}/language")
async def set_patient_language(patient_id: str, payload: LanguageIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == staff["clinic_id"]))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    patient.preferred_language = payload.language
    return {"patient_id": patient_id, "language": payload.language, "label": LANGUAGES[payload.language]}


@router.get("/api/v1/patient/my-data")
async def my_data(db: PatientDB, days: int = 30, patient=Depends(patient_session)):
    if not 1 <= days <= 90:
        raise HTTPException(422, "Choose between 1 and 90 days.")
    return await patient_data(db, patient, days)


# ---------- notes ----------

class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=8000)
    shared_with_patient: bool = False


def _note(n: ClinicNote):
    return {"id": n.id, "title": n.title, "body": n.body, "author_name": n.author_name,
            "shared_with_patient": n.shared_with_patient, "created_at": n.created_at.isoformat()}


async def _clinic_patient(db, patient_id, clinic):
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic,
                                                    Patient.is_active.is_(True)))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return patient


@router.post("/api/v1/doctor/patients/{patient_id}/notes", status_code=201)
async def add_note(patient_id: str, payload: NoteIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _clinic_patient(db, patient_id, staff["clinic_id"])
    note = ClinicNote(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id,
                      author_id=staff["clinician_id"], author_name=staff.get("name") or staff["clinician_id"],
                      created_at=_now(), **payload.model_dump())
    db.add(note)
    await db.flush()
    return _note(note)


@router.get("/api/v1/doctor/patients/{patient_id}/notes")
async def staff_notes(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _clinic_patient(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(select(ClinicNote).where(ClinicNote.patient_id == patient_id,
                                                      ClinicNote.clinic_id == staff["clinic_id"])
                             .order_by(ClinicNote.created_at.desc()))).all()
    return {"notes": [_note(n) for n in rows]}


@router.get("/api/v1/patient/notes")
async def patient_notes(db: PatientDB, patient=Depends(patient_session)):
    rows = (await db.scalars(select(ClinicNote).where(ClinicNote.patient_id == patient.id,
                                                      ClinicNote.clinic_id == patient.clinic_id,
                                                      ClinicNote.shared_with_patient.is_(True))
                             .order_by(ClinicNote.created_at.desc()))).all()
    return {"notes": [{k: v for k, v in _note(n).items() if k != "shared_with_patient"} for n in rows]}


# ---------- messaging ----------

class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=4000)
    ai_drafted: bool = False


def _message(m: PortalMessage):
    return {"id": m.id, "author_type": m.author_type, "author_name": m.author_name, "body": m.body,
            "created_at": m.created_at.isoformat(), "read_by_patient_at": m.read_by_patient_at,
            "read_by_staff_at": m.read_by_staff_at}


async def _thread(db, clinic, patient_id, limit=200):
    rows = (await db.scalars(select(PortalMessage).where(PortalMessage.clinic_id == clinic,
                                                         PortalMessage.patient_id == patient_id)
                             .order_by(PortalMessage.created_at.desc()).limit(limit))).all()
    return list(reversed(rows))


@router.get("/api/v1/patient/messages")
async def patient_thread(db: PatientDB, patient=Depends(patient_session)):
    rows = await _thread(db, patient.clinic_id, patient.id)
    await db.execute(update(PortalMessage).where(PortalMessage.patient_id == patient.id,
                                                 PortalMessage.author_type == "staff",
                                                 PortalMessage.read_by_patient_at.is_(None)).values(read_by_patient_at=_now()))
    return {"messages": [_message(m) for m in rows], "notice": t(lang_of(patient), "messages.notice")}


@router.post("/api/v1/patient/messages", status_code=201)
async def patient_send(payload: MessageIn, db: PatientDB, patient=Depends(patient_session)):
    message = PortalMessage(id=str(uuid.uuid4()), clinic_id=patient.clinic_id, patient_id=patient.id,
                            author_type="patient", author_id=patient.id, author_name=patient.full_name,
                            body=payload.body, created_at=_now(), read_by_patient_at=_now())
    db.add(message)
    # Whoever is on duty sees it: on-call staff first, otherwise the care team.
    subs = (await db.scalars(select(DigestSubscription).where(DigestSubscription.clinic_id == patient.clinic_id))).all()
    on_duty = [s for s in subs if s.role == "on_call"] or [s for s in subs if s.role == "care_coordinator"] or list(subs)
    recipients = {s.clinician_id for s in on_duty} | {patient.assigned_clinician_id}
    for clinician in sorted(recipients):
        db.add(ClinicianNotification(id=f"msg:{message.id}:{clinician}"[:64], clinic_id=patient.clinic_id,
                                     clinician_id=clinician, kind="patient_message",
                                     title=f"New message from {patient.full_name}", body=payload.body[:200],
                                     link=f"{public_url()}/#inbox/{patient.id}", created_at=_now()))
    await db.flush()
    return _message(message)


@router.get("/api/v1/doctor/inbox")
async def inbox(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    unread = func.count().filter(PortalMessage.author_type == "patient", PortalMessage.read_by_staff_at.is_(None))
    rows = (await db.execute(select(PortalMessage.patient_id, Patient.full_name, func.max(PortalMessage.created_at), unread)
                             .join(Patient, Patient.id == PortalMessage.patient_id)
                             .where(PortalMessage.clinic_id == staff["clinic_id"])
                             .group_by(PortalMessage.patient_id, Patient.full_name)
                             .order_by(unread.desc(), func.max(PortalMessage.created_at).desc()))).all()
    return {"threads": [{"patient_id": pid, "patient_name": name, "last_message_at": last, "unread": count}
                        for pid, name, last, count in rows]}


@router.get("/api/v1/doctor/patients/{patient_id}/messages")
async def staff_thread(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _clinic_patient(db, patient_id, staff["clinic_id"])
    rows = await _thread(db, staff["clinic_id"], patient_id)
    await db.execute(update(PortalMessage).where(PortalMessage.patient_id == patient_id,
                                                 PortalMessage.clinic_id == staff["clinic_id"],
                                                 PortalMessage.author_type == "patient",
                                                 PortalMessage.read_by_staff_at.is_(None)).values(read_by_staff_at=_now()))
    return {"messages": [_message(m) for m in rows]}


@router.post("/api/v1/doctor/patients/{patient_id}/messages", status_code=201)
async def staff_send(patient_id: str, payload: MessageIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Only a signed-in staff member sends. An AI draft is marked as such once a person sends it."""
    staff = require_operator(request)
    await _clinic_patient(db, patient_id, staff["clinic_id"])
    message = PortalMessage(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id,
                            author_type="staff", author_id=staff["clinician_id"],
                            author_name=staff.get("name") or staff["clinician_id"], body=payload.body,
                            created_at=_now(), read_by_staff_at=_now(), ai_drafted=payload.ai_drafted)
    db.add(message)
    await db.flush()
    return _message(message)


# ---------- data assistant ----------

def _model_id():
    return os.getenv("BEDROCK_PORTAL_MODEL_ID", "").strip()


def _converse(system: str, prompt: str) -> Optional[str]:
    """Returns None when Bedrock is not configured or fails, so callers use the offline text."""
    from bedrock_agent import _close_client, _get_bedrock_client, model_credentials_configured
    if not _model_id() or not model_credentials_configured():
        return None
    client = None
    try:
        client = _get_bedrock_client()
        reply = client.converse(modelId=_model_id(), system=[{"text": system}],
                                messages=[{"role": "user", "content": [{"text": prompt}]}],
                                inferenceConfig={"temperature": 0.2, "maxTokens": 400})
        blocks = reply.get("output", {}).get("message", {}).get("content") or []
        text = "\n\n".join(b["text"].strip() for b in blocks if isinstance(b, dict) and b.get("text"))
        return text or None
    except Exception:  # model or network errors fall back to the deterministic text
        return None
    finally:
        if client is not None:
            getattr(client, "close", lambda: None)()


def _deidentified(data: dict):
    return {"summary": data["summary"], "blood_pressure": data["blood_pressure"][-30:],
            "weight": data["weight"][-10:], "recovery": data["recovery"][-21:]}


def offline_explanation(data: dict) -> str:
    parts = []
    avg = data["summary"]["bp_average_14d"]
    if avg:
        parts.append(f"Over the last 14 days your home blood pressure averaged {avg['systolic']}/{avg['diastolic']} "
                     f"from {avg['readings']} readings.")
        if avg["systolic"] >= 130 or avg["diastolic"] >= 80:
            parts.append("That average is at or above 130/80, which your care team watches closely.")
        else:
            parts.append("That average is below 130/80.")
    else:
        parts.append("There are no home blood pressure readings in the last 14 days. Regular readings help your care team.")
    if data["blood_pressure"]:
        last = data["blood_pressure"][-1]
        parts.append(f"Your latest reading was {last['systolic']:g}/{last['diastolic']:g} on {last['measured_at'][:10]}.")
        if last["systolic"] >= 180 or last["diastolic"] >= 120:
            parts.append("That reading is very high. If you have chest pain, shortness of breath, weakness, vision "
                         "changes or confusion, call 911 now. Otherwise call your clinic today.")
    if data["summary"]["resting_hr_average_21d"]:
        parts.append(f"Your resting heart rate averaged {data['summary']['resting_hr_average_21d']:g} bpm over 21 days.")
    return " ".join(parts)


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)


@router.post("/api/v1/patient/assistant")
async def ask_assistant(payload: AskIn, db: PatientDB, patient=Depends(patient_session)):
    await rate_limit("assistant:" + patient.id, limit_setting("WINSLOW_ASSISTANT_DAILY_LIMIT", 30), timedelta(days=1),
                     "You've reached today's limit for questions. Message your care team, or try again tomorrow.")
    data = await patient_data(db, patient, 30)
    prompt = f"Patient question: {payload.question}\n\nJSON:\n{json.dumps(_deidentified(data), default=str)}"
    system = ASSISTANT_SYSTEM + ("\n" + ASSISTANT_LANGUAGE[lang_of(patient)] if lang_of(patient) in ASSISTANT_LANGUAGE else "")
    answer = await asyncio.to_thread(_converse, system, prompt)
    return {"answer": answer or offline_explanation(data), "source": "bedrock" if answer else "offline",
            "disclaimer": t(lang_of(patient), "assistant.disclaimer")}


@router.post("/api/v1/doctor/patients/{patient_id}/messages/draft")
async def draft_reply(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    patient = await _clinic_patient(db, patient_id, staff["clinic_id"])
    await rate_limit("draft:" + staff["clinician_id"], limit_setting("WINSLOW_DRAFT_DAILY_LIMIT", 300), timedelta(days=1),
                     "Daily draft limit reached. Write this reply yourself, or try again tomorrow.")
    data = await patient_data(db, patient, 30)
    thread = [{"from": m.author_type, "body": m.body} for m in (await _thread(db, staff["clinic_id"], patient_id, 10))]
    alerts = [{"kind": a.kind, "details": a.details} for a in (await db.scalars(select(BPAlert).where(
        BPAlert.patient_id == patient_id, BPAlert.clinic_id == staff["clinic_id"], BPAlert.status == "open"))).all()]
    prompt = json.dumps({"recent_messages": thread, "open_alerts": alerts, **_deidentified(data)}, default=str)
    model_draft = await asyncio.to_thread(_converse, DRAFT_SYSTEM, prompt)
    draft = model_draft or ("Thank you for your message. " + offline_explanation(data) +
                            " Your care team will review this and follow up with you.")
    return {"draft": draft, "source": "bedrock" if model_draft else "offline",
            "note": "Draft only. Review and edit before sending."}


# ---------- returning sign-in ----------

class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone_e164: str = Field(pattern=r"^\+[1-9]\d{7,14}$")


@router.post("/api/v1/portal/sign-in-link")
async def sign_in_link(payload: SignInRequest, request: Request, db: PatientDB):
    """Always answers the same way, so it cannot be used to find out who is a patient."""
    check_origin(request)
    busy = "Too many sign-in requests. Wait a few minutes and try again."
    await rate_limit("signin-ip:" + (client_ip(request) or "?"),
                     limit_setting("WINSLOW_SIGNIN_IP_HOURLY_LIMIT", 20), timedelta(hours=1), busy)
    await rate_limit("signin-phone:" + payload.phone_e164, limit_setting("WINSLOW_SIGNIN_PHONE_HOURLY_LIMIT", 5),
                     timedelta(hours=1), busy)
    from delivery import enabled as delivery_enabled, enqueue
    patient = await db.scalar(select(Patient).join(WearableEnrollment, WearableEnrollment.patient_id == Patient.id)
                              .where(Patient.phone_e164 == payload.phone_e164, Patient.clinic_id == clinic_id(),
                                     Patient.is_active.is_(True), WearableEnrollment.revoked_at.is_(None)))
    if patient and delivery_enabled():
        recent = await db.scalar(select(func.count()).select_from(PatientInvitation).where(
            PatientInvitation.patient_id == patient.id, PatientInvitation.used_at.is_(None),
            PatientInvitation.expires_at > _now()))
        if recent < 3:
            token = secrets.token_urlsafe(32)
            expiry = _now() + timedelta(minutes=15)
            db.add(PatientInvitation(token_hash=token_hash(token), patient_id=patient.id, expires_at=expiry))
            await enqueue(db, "signin:" + token_hash(token), "sms", patient.phone_e164, "Herald Health sign-in",
                          t(lang_of(patient), "sms.signin", link=public_url() + "/portal#token=" + token),
                          expires_at=expiry)
    return {"status": "If this number belongs to an enrolled patient, a sign-in link is on its way."}
