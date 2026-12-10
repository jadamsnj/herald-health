"""Clinician agent: explains what changed for a patient, applies the clinic's own protocol, cites its basis,
and drafts the next step. Staff decide; only a clinic admin can approve a draft, and nothing reaches the
patient or the record until they do (design: research thread "study endpoints and clinician agent").

Per patient, in this order:
1. What changed: one dated sentence about home BP (last 14 days vs the 14 before).
2. Why it may have changed: adherence, resting HR vs baseline, weight, missed doses, questionnaires, labs.
3. What the clinic protocol allows next: the first protocol step whose condition matches, quoted as the
   clinic wrote it. Herald ships no default medication plan; without an active protocol there is no step.
4. A draft: a clinician note, a visit agenda item or a patient message.

The facts, the condition and the protocol step are computed by rules, so they are reproducible and tested.
Bedrock (only after the AWS BAA, and with a Guardrails contextual grounding check when configured) may
only reword the draft from those facts; if it is unavailable or blocked, the rule-written draft is used.

Safety lines: thin data (fewer than the protocol's valid days, 6 by default, or no medication list) gives
a "collect data" step, never a treatment step. No dose numbers beyond what the clinic's protocol says.
Very high readings stay on the paging rule. Patient messages never mention medication changes."""
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any, Dict, List, Literal, Optional

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from clinic_admin import require_admin
from models import (AgentSuggestion, AssessmentAssignment, CareTask, ClinicNote, ClinicProtocol, LabResult, Patient,
                    PortalMessage, StaffMember, TimeLogEntry, TreatmentEvent, get_db)
from patient_language import lang_of
from preventive_metrics import _slope_per_week, _zone, bp_goal_for, daily_series
from workspace_auth import require_operator

router = APIRouter(tags=["Clinician agent"])

CONDITIONS = {
    "above_target_no_meds": "7- and 14-day home averages above goal for 14+ days, not on BP medicine",
    "above_target_on_meds": "7- and 14-day home averages above goal for 14+ days, on BP medicine, measuring regularly",
    "above_target_low_adherence": "Above goal, but readings on fewer than half the days or missed doses reported",
    "rising_toward_target": "Under goal but rising 2+ mmHg a week over 21 days",
    "at_target": "7-day home average under goal",
}
DRAFT_KINDS = ("clinic_note", "visit_agenda", "patient_message")
WINDOW = 14
TREATMENT_KINDS = ("med_start", "med_change", "med_stop", "no_change_reason", "med_list")

# Versioned background library. Each entry is shown as "related background" unless the clinic's protocol
# cites it. Wording is Herald's summary; have a clinician check each entry against the source before launch.
GUIDELINES = [
    {"id": "aha2025-home-target", "source": "2025 AHA/ACC high blood pressure guideline", "version_date": "2025-08-14",
     "section": "BP treatment goals", "text": "For most adults with high blood pressure, the treatment goal is under 130/80."},
    {"id": "aha2025-out-of-office", "source": "2025 AHA/ACC high blood pressure guideline", "version_date": "2025-08-14",
     "section": "Out-of-office BP measurement", "text": "Home BP monitoring is recommended to confirm the diagnosis and to guide treatment."},
    {"id": "aha2025-followup", "source": "2025 AHA/ACC high blood pressure guideline", "version_date": "2025-08-14",
     "section": "Follow-up", "text": "After a treatment change, reassess monthly until BP is controlled."},
    {"id": "aha-smbp-technique", "source": "AHA scientific statement on self-measured BP", "version_date": "2020-06-22",
     "section": "Technique", "text": "Readings should follow a standard technique: seated, back supported, arm at heart level, two readings a minute apart."},
]


def _now():
    return datetime.now(timezone.utc)


# ---------- protocol ----------

class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,20}$")
    when: Literal["above_target_no_meds", "above_target_on_meds", "above_target_low_adherence", "rising_toward_target", "at_target"]
    do: str = Field(min_length=3, max_length=600)
    options: List[str] = Field(default_factory=list, max_length=10)
    draft: Literal["clinic_note", "visit_agenda", "patient_message"] = "clinic_note"
    cites: List[str] = Field(default_factory=list, max_length=5)  # guideline ids the clinic relies on

    @field_validator("cites")
    @classmethod
    def known(cls, value):
        ids = {g["id"] for g in GUIDELINES}
        bad = [v for v in value if v not in ids]
        if bad:
            raise ValueError(f"Unknown guideline ids: {', '.join(bad)}")
        return value


class ProtocolIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=160)
    min_valid_days: int = Field(6, ge=3, le=14)
    recheck_days: int = Field(28, ge=7, le=120)
    drug_preferences: Optional[str] = Field(None, max_length=2000)
    steps: List[StepIn] = Field(min_length=1, max_length=20)


def _protocol(p: ClinicProtocol):
    rules = {k: v for k, v in (p.rules or {}).items() if k != "document"}
    doc = (p.rules or {}).get("document")
    return {"id": p.id, "name": p.name, "version": p.version, "status": p.status, "rules": rules,
            "document": {"filename": doc["filename"], "size_bytes": doc["size_bytes"]} if doc else None,
            "document_id": p.document_id, "created_by_name": p.created_by_name, "created_at": p.created_at.isoformat(),
            "activated_at": p.activated_at.isoformat() if p.activated_at else None}


async def active_protocol(db, clinic: str) -> Optional[ClinicProtocol]:
    return await db.scalar(select(ClinicProtocol).where(ClinicProtocol.clinic_id == clinic, ClinicProtocol.status == "active"))


@router.get("/api/v1/doctor/protocols")
async def list_protocols(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.scalars(select(ClinicProtocol).where(ClinicProtocol.clinic_id == staff["clinic_id"])
                             .order_by(ClinicProtocol.version.desc()))).all()
    return {"protocols": [_protocol(p) for p in rows], "conditions": CONDITIONS, "guidelines": GUIDELINES,
            "can_edit": staff.get("role") == "admin"}


@router.post("/api/v1/admin/protocols", status_code=201)
async def create_protocol(payload: ProtocolIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Saves a new version as a draft. Activate it to make the agent use it."""
    admin = require_admin(request)
    if len({s.id for s in payload.steps}) != len(payload.steps):
        raise HTTPException(422, "Each step needs its own id.")
    version = (await db.scalar(select(func.max(ClinicProtocol.version)).where(ClinicProtocol.clinic_id == admin["clinic_id"]))) or 0
    p = ClinicProtocol(id=str(uuid.uuid4()), clinic_id=admin["clinic_id"], name=payload.name, version=version + 1,
                       status="draft", rules=payload.model_dump(exclude={"name"}), created_by=admin["clinician_id"],
                       created_by_name=admin.get("name") or admin["clinician_id"], created_at=_now())
    db.add(p)
    await db.flush()
    return _protocol(p)


@router.post("/api/v1/admin/protocols/{protocol_id}/activate")
async def activate_protocol(protocol_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    p = await db.get(ClinicProtocol, protocol_id, with_for_update=True)
    if not p or p.clinic_id != admin["clinic_id"]:
        raise HTTPException(404, "Protocol not found.")
    await db.execute(update(ClinicProtocol).where(ClinicProtocol.clinic_id == p.clinic_id, ClinicProtocol.status == "active",
                                                  ClinicProtocol.id != p.id).values(status="retired"))
    p.status, p.activated_by, p.activated_at = "active", admin["clinician_id"], _now()
    return _protocol(p)


@router.post("/api/v1/admin/protocols/{protocol_id}/document", status_code=201)
async def attach_protocol_document(protocol_id: str, request: Request, file: UploadFile = File(...),
                                   db: AsyncSession = Depends(get_db)):
    """Keep the clinic's written protocol (PDF) with the version it describes."""
    admin = require_admin(request)
    p = await db.get(ClinicProtocol, protocol_id)
    if not p or p.clinic_id != admin["clinic_id"]:
        raise HTTPException(404, "Protocol not found.")
    content = await file.read(10 * 1024 * 1024 + 1)
    if len(content) > 10 * 1024 * 1024 or not content.startswith(b"%PDF"):
        raise HTTPException(422, "Upload the protocol as a PDF of 10 MB or less.")
    key = os.getenv("WINSLOW_DOCUMENT_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        cipher = Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_DOCUMENT_KEY before uploading files.") from error
    # Clinic-level document: stored without a patient. patient_documents requires one, so keep it on the protocol row.
    doc_id = str(uuid.uuid4())
    p.rules = {**p.rules, "document": {"id": doc_id, "filename": os.path.basename(file.filename or "protocol.pdf")[:200],
                                       "content": cipher.encrypt(content).decode(), "size_bytes": len(content)}}
    p.document_id = doc_id
    return {"document_id": doc_id}


@router.get("/api/v1/doctor/protocols/{protocol_id}/document")
async def get_protocol_document(protocol_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    from fastapi.responses import Response
    staff = require_operator(request)
    p = await db.get(ClinicProtocol, protocol_id)
    if not p or p.clinic_id != staff["clinic_id"] or not p.rules.get("document"):
        raise HTTPException(404, "No document for this protocol.")
    key = os.getenv("WINSLOW_DOCUMENT_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    doc = p.rules["document"]
    return Response(Fernet(key.encode()).decrypt(doc["content"].encode()), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{doc["filename"]}"', "Cache-Control": "no-store"})


# ---------- facts ----------

def _avg_window(values: Dict[date, float], start: date, end: date):
    pts = [v for d, v in values.items() if start <= d <= end]
    return (round(mean(pts)), len(pts)) if pts else (None, 0)


async def medication_status(db, clinic: str, patient_id: str):
    """('on' | 'none' | 'unknown', citation or None). A staff-recorded medication list wins over the intake form."""
    event = await db.scalar(select(TreatmentEvent).where(
        TreatmentEvent.clinic_id == clinic, TreatmentEvent.patient_id == patient_id,
        TreatmentEvent.kind.in_(("med_list", "med_start", "med_change", "med_stop"))).order_by(TreatmentEvent.on_date.desc()).limit(1))
    if event:
        none = event.kind == "med_stop" or (event.kind == "med_list" and event.detail.strip().lower() in ("none", "no medicines", ""))
        return ("none" if none else "on"), {"kind": "record", "label": f"Medication record {event.on_date.isoformat()}",
                                            "detail": event.detail[:200], "strength": "supports"}
    intake = await db.scalar(select(AssessmentAssignment).where(
        AssessmentAssignment.clinic_id == clinic, AssessmentAssignment.patient_id == patient_id,
        AssessmentAssignment.form_key == "htn_intake", AssessmentAssignment.status == "completed")
        .order_by(AssessmentAssignment.completed_at.desc()).limit(1))
    if intake:
        meds = str((intake.answers or {}).get("medicines") or "").strip()
        return ("on" if meds else "none"), {"kind": "record", "label": f"BP program intake {intake.completed_at.date().isoformat()}",
                                            "detail": f"Medicines: {meds or 'none listed'}", "strength": "supports"}
    return "unknown", None


async def gather(db, patient: Patient, today: date, protocol: Optional[ClinicProtocol]) -> Dict[str, Any]:
    clinic = patient.clinic_id
    series = (await daily_series(db, clinic, [patient.id], today - timedelta(days=60), today)).get(patient.id, {})
    sys_, dia = series.get("systolic", {}), series.get("diastolic", {})
    goal = (await bp_goal_for(db, clinic, [patient]))[patient.id]
    cur_start, prev_start = today - timedelta(days=WINDOW - 1), today - timedelta(days=2 * WINDOW - 1)
    s14, n14 = _avg_window(sys_, cur_start, today)
    d14, _ = _avg_window(dia, cur_start, today)
    s7, n7 = _avg_window(sys_, today - timedelta(days=6), today)
    d7, _ = _avg_window(dia, today - timedelta(days=6), today)
    sp, np_ = _avg_window(sys_, prev_start, cur_start - timedelta(days=1))
    dp, _ = _avg_window(dia, prev_start, cur_start - timedelta(days=1))
    first = min(sys_) if sys_ else None
    min_valid = (protocol.rules.get("min_valid_days") if protocol else None) or 6
    meds, meds_cite = await medication_status(db, clinic, patient.id)
    since = today - timedelta(days=28)
    treated = await db.scalar(select(TreatmentEvent).where(
        TreatmentEvent.clinic_id == clinic, TreatmentEvent.patient_id == patient.id, TreatmentEvent.on_date >= since,
        TreatmentEvent.kind.in_(("med_start", "med_change", "no_change_reason"))).order_by(TreatmentEvent.on_date.desc()).limit(1))
    return {"patient": patient, "goal": goal, "today": today, "series": series,
            "s14": s14, "d14": d14, "n14": n14, "s7": s7, "d7": d7, "n7": n7, "sp": sp, "dp": dp, "np": np_,
            "first_reading": first, "slope": _slope_per_week(sys_, today), "min_valid": min_valid,
            "meds": meds, "meds_cite": meds_cite, "treated_recently": treated,
            "above_14d": above_goal_14d(sys_, dia, goal, today)}


async def why_factors(db, f: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Context that may explain the change. Each item carries its own citation."""
    p, today, series = f["patient"], f["today"], f["series"]
    out = []
    if f["n14"] < 10:
        out.append({"text": f"Readings on {f['n14']} of the last 14 days.",
                    "citation": {"kind": "reading", "label": "Home BP readings", "detail": f"{today - timedelta(days=13)} to {today}", "strength": "supports"}})
    rhr = series.get("resting_hr", {})
    if rhr:
        latest = max(rhr)
        base = [v for d, v in rhr.items() if latest - timedelta(days=21) <= d < latest]
        if len(base) >= 7 and mean(base):
            week = [v for d, v in rhr.items() if d > latest - timedelta(days=7)]
            delta = round(mean(week) - mean(base))
            if abs(delta) >= 5:
                out.append({"text": f"Resting heart rate {abs(delta)} bpm {'above' if delta > 0 else 'below'} the 21-day baseline this week.",
                            "citation": {"kind": "reading", "label": "Wearable resting heart rate", "detail": f"week to {latest}", "strength": "related"}})
    weight = series.get("weight", {})
    recent = sorted((d, v) for d, v in weight.items() if d >= today - timedelta(days=30))
    if len(recent) >= 2 and abs(recent[-1][1] - recent[0][1]) >= 2:
        change = round(recent[-1][1] - recent[0][1], 1)
        out.append({"text": f"Weight {'up' if change > 0 else 'down'} {abs(change)} in 30 days.",
                    "citation": {"kind": "reading", "label": "Home weight", "detail": f"{recent[0][0]} to {recent[-1][0]}", "strength": "related"}})
    forms = (await db.scalars(select(AssessmentAssignment).where(
        AssessmentAssignment.clinic_id == p.clinic_id, AssessmentAssignment.patient_id == p.id,
        AssessmentAssignment.status == "completed", AssessmentAssignment.completed_at >= datetime.combine(today - timedelta(days=180), datetime.min.time(), _zone()))
        .order_by(AssessmentAssignment.completed_at))).all()
    latest = {a.form_key: a for a in forms}
    intake = latest.get("htn_intake")
    if intake and isinstance((intake.answers or {}).get("missed_doses"), (int, float)) and intake.answers["missed_doses"] > 0:
        out.append({"text": f"Reported missing BP medicine on {int(intake.answers['missed_doses'])} of 7 days.",
                    "citation": {"kind": "assessment", "label": f"BP program intake {intake.completed_at.date()}", "detail": "missed doses", "strength": "supports"}})
    tech = latest.get("bp_technique")
    if tech and tech.score is not None and tech.score < 6:
        out.append({"text": f"Home BP technique check: {int(tech.score)} of 6 steps right.",
                    "citation": {"kind": "assessment", "label": f"BP technique check {tech.completed_at.date()}", "detail": tech.band or "", "strength": "supports"}})
    phq = latest.get("phq9")
    if phq and phq.score is not None and phq.score >= 10:
        out.append({"text": f"PHQ-9 {int(phq.score)} ({phq.band}).",
                    "citation": {"kind": "assessment", "label": f"PHQ-9 {phq.completed_at.date()}", "detail": f"source: {phq.source}", "strength": "related"}})
    sleep = latest.get("sleep_check")
    if sleep and sleep.score is not None and sleep.score >= 2:
        out.append({"text": "Sleep apnea warning signs on the sleep check.",
                    "citation": {"kind": "assessment", "label": f"Sleep check {sleep.completed_at.date()}", "detail": sleep.band or "", "strength": "related"}})
    labs = (await db.scalars(select(LabResult).where(
        LabResult.clinic_id == p.clinic_id, LabResult.patient_id == p.id, LabResult.status == "final",
        LabResult.flag.in_(("H", "L", "A")), LabResult.collected_at >= datetime.combine(today - timedelta(days=365), datetime.min.time(), _zone()))
        .order_by(LabResult.collected_at))).all()
    for code in {r.code: r for r in labs}:
        r = next(x for x in reversed(labs) if x.code == code)
        out.append({"text": f"{r.name} {r.value:g} {r.unit or ''} ({'high' if r.flag == 'H' else 'low' if r.flag == 'L' else 'abnormal'}).".replace(" )", ")"),
                    "citation": {"kind": "lab", "label": f"{r.name} {r.collected_at.date()}", "detail": r.source, "strength": "related"}})
    return out


def situation(f: Dict[str, Any], factors) -> str:
    if f["n14"] < f["min_valid"]:
        return "thin_data"
    if f["s7"] is not None and not (f["s7"] >= f["goal"][0] or (f["d7"] or 0) >= f["goal"][1]):
        return "rising_toward_target" if f["slope"] is not None and f["slope"] >= 2 else "at_target"
    if not f["above_14d"]:
        return "watch"
    low_adherence = f["n14"] < 7 or any("missing BP medicine" in x["text"] or "technique" in x["text"] for x in factors)
    if low_adherence:
        return "above_target_low_adherence"
    if f["meds"] == "unknown":
        return "missing_medications"
    return "above_target_on_meds" if f["meds"] == "on" else "above_target_no_meds"


def what_changed(f: Dict[str, Any]) -> str:
    t = f["today"]
    if f["s14"] is None:
        return "No home blood pressure readings in the last 14 days."
    cur = f"Home BP averaged {f['s14']}/{f['d14']} on {f['n14']} day{'' if f['n14'] == 1 else 's'} ({t - timedelta(days=WINDOW - 1):%b %-d} to {t:%b %-d})"
    if f["sp"] is None:
        return cur + ", the first readings on record." if f["first_reading"] and (t - f["first_reading"]).days < WINDOW else cur + "."
    direction = "up" if f["s14"] > f["sp"] else "down" if f["s14"] < f["sp"] else "unchanged"
    return f"{cur}, {direction} from {f['sp']}/{f['dp']} in the 14 days before. Goal: under {f['goal'][0]}/{f['goal'][1]}."


PATIENT_MESSAGES = {
    "thin_data": {"en": "Hi {first}, we haven't seen many blood pressure readings from you lately. Could you take 2 readings in the "
                        "morning and 2 in the evening for the next week? It helps your care team plan your care.",
                  "es": "Hola {first}, últimamente no hemos visto muchas lecturas de su presión. ¿Podría tomar 2 lecturas en la mañana "
                        "y 2 en la noche durante la próxima semana? Así su equipo de salud puede planear su cuidado."},
    "above_target_low_adherence": {
        "en": "Hi {first}, your care team is reviewing your recent blood pressure readings. To help us get an accurate picture, please "
              "measure twice in the morning and twice in the evening this week, seated and rested for 5 minutes first. "
              "We'll be in touch about next steps.",
        "es": "Hola {first}, su equipo de salud está revisando sus lecturas recientes de presión. Para tener una idea clara, por favor "
              "mídase dos veces en la mañana y dos en la noche esta semana, sentado y después de descansar 5 minutos. "
              "Nos comunicaremos con usted sobre los siguientes pasos."},
}


def build_suggestion(f, factors, kind: str, protocol: Optional[ClinicProtocol]):
    """Returns (next_step, draft_kind, draft_text, citations). Rules only; no model involved."""
    p, goal, today = f["patient"], f["goal"], f["today"]
    first = (p.full_name or "").split(" ")[0]
    lang = lang_of(p)
    readings_cite = {"id": "c1", "kind": "reading", "label": "Home BP readings",
                     "detail": f"{today - timedelta(days=WINDOW - 1)} to {today}, {f['n14']} days", "strength": "supports"}
    cites = [readings_cite]
    if f["meds_cite"]:
        cites.append({"id": f"c{len(cites) + 1}", **f["meds_cite"]})
    for x in factors:
        x["citation"] = {"id": f"c{len(cites) + 1}", **x["citation"]}
        cites.append(x["citation"])
    if kind == "thin_data":
        step = {"text": f"Collect more readings before any treatment decision: {f['n14']} valid days in the last 14, "
                        f"the protocol needs {f['min_valid']}.", "step_id": None, "options": []}
        return step, "patient_message", PATIENT_MESSAGES["thin_data"][lang].format(first=first), cites
    if kind == "missing_medications":
        step = {"text": "Confirm the current medication list before choosing a step (none recorded in Herald or the intake form).",
                "step_id": None, "options": []}
        draft = (f"{what_changed(f)}\nMedication list not on file. Confirm current BP medicines (or none) at the next contact, "
                 f"then record them in Herald so the protocol step can be applied.")
        return step, "visit_agenda", draft, cites
    rule = None
    if protocol:
        rule = next((s for s in protocol.rules.get("steps", []) if s["when"] == kind), None)
    if not protocol or not rule:
        reason = "No active clinic protocol." if not protocol else f"The clinic protocol (v{protocol.version}) has no step for this situation."
        step = {"text": reason + " An admin can add one under Admin, Protocol.", "step_id": None, "options": []}
        draft = f"{what_changed(f)}\n{reason} Review and decide; record the decision in Herald."
        return step, "visit_agenda", draft, cites
    cites.append({"id": f"c{len(cites) + 1}", "kind": "protocol", "label": f"{protocol.name} v{protocol.version}, step {rule['id']}",
                  "detail": rule["do"], "strength": "supports"})
    for gid in rule.get("cites", []):
        g = next(g for g in GUIDELINES if g["id"] == gid)
        cites.append({"id": f"c{len(cites) + 1}", "kind": "guideline", "label": f"{g['source']} ({g['version_date']}), {g['section']}",
                      "detail": g["text"], "strength": "supports"})
    for g in GUIDELINES:
        if g["id"] not in rule.get("cites", []) and (g["id"] == "aha2025-home-target" or
                                                      (kind == "above_target_low_adherence" and g["id"] == "aha-smbp-technique")):
            cites.append({"id": f"c{len(cites) + 1}", "kind": "guideline", "label": f"{g['source']} ({g['version_date']}), {g['section']}",
                          "detail": g["text"], "strength": "related"})
    step = {"text": rule["do"], "step_id": rule["id"], "options": rule.get("options", []),
            "protocol_id": protocol.id, "protocol_version": protocol.version}
    draft_kind = rule.get("draft", "clinic_note")
    if draft_kind == "patient_message":
        # Patient messages never carry medication changes, whatever the step says.
        text = PATIENT_MESSAGES.get(kind, PATIENT_MESSAGES["above_target_low_adherence"])[lang].format(first=first)
    else:
        why = " ".join(x["text"] for x in factors) or "No other changes found in wearables, weight, questionnaires or labs."
        options = ("\nOptions in the clinic protocol: " + "; ".join(rule["options"]) + ".") if rule.get("options") else ""
        recheck = protocol.rules.get("recheck_days", 28)
        text = (f"{what_changed(f)}\nContext: {why}\nProtocol {protocol.name} v{protocol.version}, step {rule['id']}: {rule['do']}{options}\n"
                f"Recheck home BP average in {recheck} days.")
        if draft_kind == "visit_agenda":
            text = "Visit agenda: " + text
    return step, draft_kind, text, cites


def _reword_with_bedrock(draft: str, facts: str):
    """Optional: Bedrock rewords the draft from the facts only. Returns (text, generator, grounding)."""
    from hipaa import phi_to_cloud_ai_allowed
    model = os.getenv("BEDROCK_AGENT_MODEL_ID")
    if not model or not phi_to_cloud_ai_allowed():
        return draft, "rules", {"checked": False, "reason": "Bedrock off (no model or BAA not signed)"}
    try:
        from bedrock_agent import _get_bedrock_client
        client = _get_bedrock_client()
        request = {"modelId": model, "inferenceConfig": {"temperature": 0, "maxTokens": 500},
                   "system": [{"text": "Rewrite the draft for a busy clinician: same facts, same numbers, no new clinical claims, "
                                       "no doses, no diagnoses. Keep it under 120 words."}],
                   "messages": [{"role": "user", "content": [
                       {"guardContent": {"text": {"text": facts, "qualifiers": ["grounding_source"]}}},
                       {"guardContent": {"text": {"text": "Rewrite this draft.", "qualifiers": ["query"]}}},
                       {"text": draft}]}]}
        guard = os.getenv("BEDROCK_GUARDRAIL_ID")
        if guard:
            request["guardrailConfig"] = {"guardrailIdentifier": guard, "guardrailVersion": os.getenv("BEDROCK_GUARDRAIL_VERSION", "DRAFT"),
                                          "trace": "enabled"}
        reply = client.converse(**request)
        if reply.get("stopReason") == "guardrail_intervened":
            return draft, "rules", {"checked": True, "result": "blocked", "note": "Grounding check blocked the reworded draft."}
        text = "\n".join(b["text"] for b in reply["output"]["message"]["content"] if b.get("text")).strip()
        return (text or draft), ("bedrock" if text else "rules"), {"checked": bool(guard), "result": "passed" if guard else "unchecked"}
    except Exception as error:  # any Bedrock failure falls back to the rule-written draft
        return draft, "rules", {"checked": False, "reason": type(error).__name__}


async def run_for_patient(db, patient: Patient, trigger: str = "staff") -> Optional[AgentSuggestion]:
    today = datetime.now(_zone()).date()
    protocol = await active_protocol(db, patient.clinic_id)
    f = await gather(db, patient, today, protocol)
    factors = await why_factors(db, f)
    kind = situation(f, factors)
    if kind in ("at_target", "watch") and trigger == "morning":
        return None
    if kind in ("at_target", "watch"):
        step = {"text": "Under goal: continue the current plan." if kind == "at_target"
                else "Above goal, but not yet for 14 days: keep watching; the agent drafts a step at 14 days.",
                "step_id": None, "options": []}
        draft_kind, draft = "clinic_note", what_changed(f)
        cites = [{"id": "c1", "kind": "reading", "label": "Home BP readings",
                  "detail": f"{today - timedelta(days=WINDOW - 1)} to {today}, {f['n14']} days", "strength": "supports"}]
    else:
        step, draft_kind, draft, cites = build_suggestion(f, factors, kind, protocol)
    facts = json.dumps({"what_changed": what_changed(f), "context": [x["text"] for x in factors], "step": step["text"],
                        "options": step.get("options", [])})
    generator, grounding = "rules", {"checked": False}
    if draft_kind != "patient_message":
        draft, generator, grounding = _reword_with_bedrock(draft, facts)
    await db.execute(update(AgentSuggestion).where(AgentSuggestion.patient_id == patient.id, AgentSuggestion.status == "pending")
                     .values(status="superseded"))
    s = AgentSuggestion(id=str(uuid.uuid4()), clinic_id=patient.clinic_id, patient_id=patient.id, created_at=_now(), trigger=trigger,
                        status="pending", situation=kind, what_changed=what_changed(f), why=factors, next_step=step,
                        citations=cites, draft_kind=draft_kind, draft_text=draft[:4000], language=lang_of(patient),
                        generator=generator, grounding=grounding)
    db.add(s)
    await db.flush()
    return s


def needs_treatment_decision(f) -> bool:
    """Worklist flag: above goal 14+ days and no treatment change (or documented reason) in 28 days."""
    return f["above_14d"] and f["n14"] >= f["min_valid"] and not f["treated_recently"]


async def morning_run(db, clinic: str) -> Dict[str, int]:
    """06:30 prepare phase: a fresh suggestion for each patient who needs a treatment decision or more data,
    at most once a week per patient. Staff still decide; nothing is sent."""
    made = 0
    patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True)))).all()
    recent = set((await db.scalars(select(AgentSuggestion.patient_id).where(
        AgentSuggestion.clinic_id == clinic, AgentSuggestion.created_at >= _now() - timedelta(days=7)))).all())
    for p in patients:
        if p.id not in recent and await run_for_patient(db, p, "morning"):
            made += 1
    return {"suggestions": made}


def above_goal_14d(sys_: Dict[date, float], dia: Dict[date, float], goal, today: date) -> bool:
    """Same test as gather(): 7- and 14-day home averages at or above goal, with readings going back 14+ days."""
    if not sys_ or (today - min(sys_)).days < WINDOW - 1:
        return False
    def above(days):
        s, _ = _avg_window(sys_, today - timedelta(days=days - 1), today)
        d, _ = _avg_window(dia, today - timedelta(days=days - 1), today)
        return s is not None and (s >= goal[0] or (d or 0) >= goal[1])
    return above(7) and above(WINDOW)


async def treated_since(db, clinic: str, ids: List[str], since: date) -> set:
    return set((await db.scalars(select(TreatmentEvent.patient_id).where(
        TreatmentEvent.clinic_id == clinic, TreatmentEvent.patient_id.in_(ids or [""]), TreatmentEvent.on_date >= since,
        TreatmentEvent.kind.in_(("med_start", "med_change", "no_change_reason"))))).all())


# ---------- staff API ----------

def _out(s: AgentSuggestion, name: Optional[str] = None):
    return {"id": s.id, "patient_id": s.patient_id, "patient_name": name, "created_at": s.created_at.isoformat(), "trigger": s.trigger,
            "status": s.status, "situation": s.situation, "situation_label": CONDITIONS.get(s.situation, {
                "thin_data": "Not enough readings to decide", "missing_medications": "Medication list missing",
                "watch": "Above goal for less than 14 days"}.get(s.situation, s.situation)),
            "what_changed": s.what_changed, "why": s.why, "next_step": s.next_step, "citations": s.citations,
            "draft_kind": s.draft_kind, "draft_text": s.draft_text, "language": s.language, "generator": s.generator,
            "grounding": s.grounding, "final_text": s.final_text, "edited": s.edited, "decided_by_name": s.decided_by_name,
            "decided_at": s.decided_at.isoformat() if s.decided_at else None, "dismiss_reason": s.dismiss_reason}


async def _patient(db, patient_id, clinic) -> Patient:
    p = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic))
    if not p:
        raise HTTPException(404, "Patient not found in this clinic.")
    return p


@router.post("/api/v1/doctor/patients/{patient_id}/agent/run", status_code=201)
async def run(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    s = await run_for_patient(db, await _patient(db, patient_id, staff["clinic_id"]), "staff")
    return _out(s)


@router.get("/api/v1/doctor/patients/{patient_id}/agent")
async def patient_suggestions(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(select(AgentSuggestion).where(AgentSuggestion.patient_id == patient_id,
                                                           AgentSuggestion.clinic_id == staff["clinic_id"])
                             .order_by(AgentSuggestion.created_at.desc()).limit(20))).all()
    return {"suggestions": [_out(s) for s in rows], "can_approve": staff.get("role") == "admin"}


@router.get("/api/v1/doctor/agent/suggestions")
async def queue(request: Request, status: str = "pending", db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if status not in ("pending", "approved", "dismissed"):
        raise HTTPException(422, "Choose pending, approved or dismissed.")
    rows = (await db.execute(select(AgentSuggestion, Patient.full_name).join(Patient, Patient.id == AgentSuggestion.patient_id)
                             .where(AgentSuggestion.clinic_id == staff["clinic_id"], AgentSuggestion.status == status)
                             .order_by(AgentSuggestion.created_at.desc()).limit(200))).all()
    return {"suggestions": [_out(s, name) for s, name in rows], "can_approve": staff.get("role") == "admin"}


class TreatmentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["med_start", "med_change", "med_stop", "no_change_reason", "med_list"]
    detail: str = Field(min_length=1, max_length=1000)
    on_date: Optional[date] = None


class ApproveIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    final_text: str = Field(min_length=1, max_length=4000)
    treatment: Optional[TreatmentIn] = None


@router.post("/api/v1/admin/agent/suggestions/{suggestion_id}/approve")
async def approve(suggestion_id: str, payload: ApproveIn, request: Request, db: AsyncSession = Depends(get_db)):
    """A clinic admin approves the (possibly edited) draft. It is then sent or filed, and who/what/when is kept."""
    admin = require_admin(request)
    s = await db.get(AgentSuggestion, suggestion_id, with_for_update=True)
    if not s or s.clinic_id != admin["clinic_id"] or s.status != "pending":
        raise HTTPException(404, "Pending suggestion not found.")
    patient = await db.get(Patient, s.patient_id)
    name, now = admin.get("name") or admin["clinician_id"], _now()
    s.final_text, s.edited = payload.final_text, payload.final_text.strip() != s.draft_text.strip()
    s.status, s.decided_by, s.decided_by_name, s.decided_at = "approved", admin["clinician_id"], name, now
    filed = {}
    if s.draft_kind == "patient_message":
        m = PortalMessage(id=str(uuid.uuid4()), clinic_id=s.clinic_id, patient_id=s.patient_id, author_type="staff",
                          author_id=admin["clinician_id"], author_name=name, body=payload.final_text, created_at=now, ai_drafted=True)
        db.add(m)
        filed["message_id"] = m.id
    elif s.draft_kind == "clinic_note":
        n = ClinicNote(id=str(uuid.uuid4()), clinic_id=s.clinic_id, patient_id=s.patient_id, author_id=admin["clinician_id"],
                       author_name=name, title="Care plan note (agent draft, approved)", body=payload.final_text,
                       shared_with_patient=False, created_at=now)
        db.add(n)
        filed["note_id"] = n.id
    else:
        owner = await db.scalar(select(StaffMember).where(StaffMember.clinic_id == s.clinic_id,
                                                          StaffMember.clinician_id == patient.assigned_clinician_id))
        t = CareTask(id=str(uuid.uuid4()), clinic_id=s.clinic_id, patient_id=s.patient_id, title="Visit agenda item",
                     detail=payload.final_text[:2000], assignee_id=patient.assigned_clinician_id,
                     assignee_name=(owner.name if owner else patient.assigned_clinician_id), due_on=datetime.now(_zone()).date() + timedelta(days=7),
                     status="open", source=f"agent:{s.id}"[:40], created_by=admin["clinician_id"], created_at=now)
        db.add(t)
        filed["task_id"] = t.id
    if payload.treatment:
        e = TreatmentEvent(id=str(uuid.uuid4()), clinic_id=s.clinic_id, patient_id=s.patient_id,
                           on_date=payload.treatment.on_date or datetime.now(_zone()).date(), kind=payload.treatment.kind,
                           detail=payload.treatment.detail, source="agent", recorded_by=admin["clinician_id"], created_at=now)
        db.add(e)
        filed["treatment_event_id"] = e.id
    return {**_out(s), "filed": filed}


class DismissIn(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


@router.post("/api/v1/doctor/agent/suggestions/{suggestion_id}/dismiss")
async def dismiss(suggestion_id: str, payload: DismissIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    s = await db.get(AgentSuggestion, suggestion_id, with_for_update=True)
    if not s or s.clinic_id != staff["clinic_id"] or s.status != "pending":
        raise HTTPException(404, "Pending suggestion not found.")
    s.status, s.dismiss_reason = "dismissed", payload.reason
    s.decided_by, s.decided_by_name, s.decided_at = staff["clinician_id"], staff.get("name") or staff["clinician_id"], _now()
    return _out(s)


@router.post("/api/v1/doctor/patients/{patient_id}/treatment-events", status_code=201)
async def record_treatment(patient_id: str, payload: TreatmentIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Record a medication list, a change, or a reason not to change. Feeds the agent and the study."""
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    on = payload.on_date or datetime.now(_zone()).date()
    if on > datetime.now(_zone()).date():
        raise HTTPException(422, "The date can't be in the future.")
    e = TreatmentEvent(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id, on_date=on, kind=payload.kind,
                       detail=payload.detail, source="staff", recorded_by=staff["clinician_id"], created_at=_now())
    db.add(e)
    return {"id": e.id, "kind": e.kind, "on_date": on.isoformat(), "detail": e.detail}


@router.get("/api/v1/doctor/patients/{patient_id}/treatment-events")
async def list_treatment(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(select(TreatmentEvent).where(TreatmentEvent.patient_id == patient_id, TreatmentEvent.clinic_id == staff["clinic_id"])
                             .order_by(TreatmentEvent.on_date.desc()))).all()
    return {"events": [{"id": e.id, "kind": e.kind, "on_date": e.on_date.isoformat(), "detail": e.detail, "source": e.source} for e in rows]}


# ---------- study metrics ----------

def _median(values):
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else round((values[mid - 1] + values[mid]) / 2, 1)


@router.get("/api/v1/doctor/study/metrics")
async def study_metrics(request: Request, db: AsyncSession = Depends(get_db)):
    """The study endpoints from the design: each with its numerator, denominator and who is left out, so
    nothing missing is counted as a success."""
    staff = require_operator(request)
    clinic = staff["clinic_id"]
    today = datetime.now(_zone()).date()
    patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True)))).all()
    ids = [p.id for p in patients]
    series = await daily_series(db, clinic, ids, today - timedelta(days=400), today)
    goals = await bp_goal_for(db, clinic, patients)

    drops, too_early, missing = [], 0, 0
    controlled, control_n, adherent, adherence_n = 0, 0, 0, 0
    for p in patients:
        sys_ = series.get(p.id, {}).get("systolic", {})
        if not sys_:
            missing += 1
            continue
        start = min(sys_)
        if (today - start).days >= 89:
            first = [v for d, v in sys_.items() if start <= d <= start + timedelta(days=6)]
            last = [v for d, v in sys_.items() if start + timedelta(days=83) <= d <= start + timedelta(days=89)]
            if len(first) >= 3 and len(last) >= 3:
                drops.append(round(mean(last) - mean(first), 1))
            else:
                missing += 1
        else:
            too_early += 1
        week = [(d, v) for d, v in sys_.items() if d > today - timedelta(days=7)]
        if len(week) >= 3:
            control_n += 1
            dia = series[p.id].get("diastolic", {})
            s7 = mean(v for _, v in week)
            d7 = mean(dia[d] for d, _ in week if d in dia) if dia else 0
            if s7 < goals[p.id][0] and d7 < goals[p.id][1]:
                controlled += 1
        if (today - start).days >= 29:
            adherence_n += 1
            if sum(1 for d in sys_ if d > today - timedelta(days=30)) >= 16:
                adherent += 1

    tasks = (await db.scalars(select(CareTask).where(CareTask.clinic_id == clinic, CareTask.created_at >= _now() - timedelta(days=90),
                                                     CareTask.source != "manual"))).all()
    due = [t for t in tasks if t.created_at <= _now() - timedelta(days=7)]
    closed7 = sum(1 for t in due if t.completed_at and t.completed_at - t.created_at <= timedelta(days=7))

    first_flag = {}
    for s in (await db.scalars(select(AgentSuggestion).where(AgentSuggestion.clinic_id == clinic,
                                                             AgentSuggestion.situation.like("above_target%"))
                               .order_by(AgentSuggestion.created_at))).all():
        first_flag.setdefault(s.patient_id, s.created_at.astimezone(_zone()).date())
    days_to_change, waiting = [], 0
    for pid, flagged in first_flag.items():
        change = await db.scalar(select(func.min(TreatmentEvent.on_date)).where(
            TreatmentEvent.clinic_id == clinic, TreatmentEvent.patient_id == pid, TreatmentEvent.on_date >= flagged,
            TreatmentEvent.kind.in_(("med_start", "med_change", "no_change_reason"))))
        if change:
            days_to_change.append((change - flagged).days)
        else:
            waiting += 1

    month_start = today - timedelta(days=29)
    minutes = await db.scalar(select(func.coalesce(func.sum(TimeLogEntry.minutes), 0)).where(
        TimeLogEntry.clinic_id == clinic, TimeLogEntry.logged_on >= month_start)) or 0

    decided = (await db.scalars(select(AgentSuggestion).where(AgentSuggestion.clinic_id == clinic,
                                                              AgentSuggestion.status.in_(("approved", "dismissed"))))).all()
    pct = lambda a, b: round(100 * a / b) if b else None
    return {
        "as_of": today.isoformat(), "patients": len(patients),
        "sbp_change_90d": {"label": "Home systolic change, days 1-7 vs days 84-90", "median_mmhg": _median(drops),
                           "dropped_5_or_more": sum(1 for d in drops if d <= -5), "n": len(drops),
                           "not_yet_90_days": too_early, "missing_readings": missing},
        "control_rate": {"label": "Under goal on 7-day home average", "pct": pct(controlled, control_n), "n": control_n,
                         "excluded_too_few_readings": len(patients) - control_n},
        "followups_closed_7d": {"label": "Alert and agent follow-ups closed within 7 days", "pct": pct(closed7, len(due)), "n": len(due)},
        "days_to_treatment_decision": {"label": "Days from first above-goal flag to a treatment change or documented reason",
                                       "median_days": _median(days_to_change), "n": len(days_to_change), "still_open": waiting},
        "staff_minutes_per_patient_month": {"label": "Logged care-team minutes per patient, last 30 days",
                                            "value": round(minutes / len(patients), 1) if patients else None,
                                            "note": "Counts only time logged in Herald."},
        "adherence_16_of_30": {"label": "Measured BP on 16+ of the last 30 days", "pct": pct(adherent, adherence_n), "n": adherence_n},
        "agent": {"approved": sum(1 for s in decided if s.status == "approved"),
                  "approved_unedited": sum(1 for s in decided if s.status == "approved" and not s.edited),
                  "dismissed": sum(1 for s in decided if s.status == "dismissed")},
    }
