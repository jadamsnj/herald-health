"""Care management for the clinic team: the patient roster, the patient chart, tags, care tasks,
note templates, a time log, and clinic-defined alert rules on daily wearable and home metrics.

Rules of the road, as in the rest of Herald:
- Everything is scoped to the signed-in staff member's clinic.
- Missing data stays missing: averages and changes are null when there is nothing to average.
- Alert rules only flag; a person decides what to do. Rule alerts reach staff in the app (and browser push,
  which carries no patient details)."""
import hashlib
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bp_alerts import _recipients
from clinic_admin import require_admin
from models import (AlertRule, BPAlert, CareTask, ClinicAppointment, ClinicianNotification, DailySummary,
                    DailyTriageScore, NoteTemplate, Patient, PatientDailyCheckIn, PortalMessage, RuleAlertEvent,
                    SpotObservation, TimeLogEntry, get_db)
from patient_portal import _zone, patient_data
from preventive_metrics import METRICS, bp_goal_for, daily_series, period_stats, preventive_summary
from workspace_auth import public_url, require_operator

router = APIRouter(tags=["Care management"])

MetricId = Literal["systolic", "diastolic", "weight", "resting_hr", "hrv", "sleep_minutes", "steps", "spo2",
                   "resp_rate", "skin_temp_delta"]
RuleKind = Literal["above", "below", "baseline_above_pct", "baseline_below_pct"]
Role = Literal["clinician", "care_coordinator", "on_call"]
BASELINE_DAYS, BASELINE_MIN_DAYS = 21, 7

ACTION_ORDER = ["Call", "Book visit", "Confirm reading", "Reply", "Close follow-up", "Remind to measure", "Review"]

RULE_LIBRARY = [
    {"name": "HRV below baseline", "metric": "hrv", "kind": "baseline_below_pct", "value": 20, "streak_days": 2},
    {"name": "Resting heart rate above baseline", "metric": "resting_hr", "kind": "baseline_above_pct", "value": 10, "streak_days": 3},
    {"name": "Short sleep", "metric": "sleep_minutes", "kind": "below", "value": 360, "streak_days": 3},
    {"name": "Weight gain vs baseline", "metric": "weight", "kind": "baseline_above_pct", "value": 2, "streak_days": 1},
    {"name": "Low activity", "metric": "steps", "kind": "below", "value": 2000, "streak_days": 3},
    {"name": "Low blood oxygen", "metric": "spo2", "kind": "below", "value": 92, "streak_days": 1},
    {"name": "Home systolic above 140", "metric": "systolic", "kind": "above", "value": 140, "streak_days": 3},
]


def _now():
    return datetime.now(timezone.utc)


def _today():
    return datetime.now(_zone()).date()


def _hash(*parts) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()


async def _patient(db, patient_id: str, clinic: str) -> Patient:
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic,
                                                    Patient.is_active.is_(True) | (Patient.enrollment == "comparison")))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return patient


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 1) if values else None


# ---------- roster ----------

@router.get("/api/v1/doctor/patients/roster")
async def roster(request: Request, tag: Optional[str] = None, q: Optional[str] = None,
                 db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    clinic, today = staff["clinic_id"], _today()
    patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True))
                                 .order_by(Patient.full_name))).all()
    if tag:
        patients = [p for p in patients if tag.lower() in (t.lower() for t in (p.tags or []))]
    if q:
        patients = [p for p in patients if q.lower() in p.full_name.lower()
                    or any(q.lower() in t.lower() for t in (p.tags or []))]
    ids = [p.id for p in patients]
    series = await daily_series(db, clinic, ids, today - timedelta(days=90), today)
    goals = await bp_goal_for(db, clinic, patients)
    count = lambda model, *where: db.execute(select(model.patient_id, func.count()).where(
        model.clinic_id == clinic, model.patient_id.in_(ids or [""]), *where).group_by(model.patient_id))
    open_bp = dict((await count(BPAlert, BPAlert.status == "open")).all())
    open_rules = dict((await count(RuleAlertEvent, RuleAlertEvent.status == "open")).all())
    unread = dict((await count(PortalMessage, PortalMessage.author_type == "patient",
                               PortalMessage.read_by_staff_at.is_(None))).all())
    tasks = dict((await count(CareTask, CareTask.status == "open")).all())
    task_rows = defaultdict(list)
    for t in (await db.scalars(select(CareTask).where(CareTask.clinic_id == clinic, CareTask.status == "open",
                                                      CareTask.patient_id.in_(ids or [""])))).all():
        task_rows[t.patient_id].append({"due_on": t.due_on.isoformat()})
    bp_open = defaultdict(set)
    for pid, kind in (await db.execute(select(BPAlert.patient_id, BPAlert.kind).where(
            BPAlert.clinic_id == clinic, BPAlert.status == "open", BPAlert.patient_id.in_(ids or [""])))).all():
        bp_open[pid].add(kind)
    tiers = {}
    for row in (await db.execute(select(DailyTriageScore.patient_id, DailyTriageScore.tier, DailyTriageScore.summary_date)
                                 .where(DailyTriageScore.clinic_id == clinic, DailyTriageScore.patient_id.in_(ids or [""]),
                                        DailyTriageScore.summary_date >= today - timedelta(days=2))
                                 .order_by(DailyTriageScore.summary_date))).all():
        tiers[row.patient_id] = row.tier
    last_sync = dict((await db.execute(select(DailySummary.patient_id, func.max(DailySummary.last_sync_utc)).where(
        DailySummary.clinic_id == clinic, DailySummary.patient_id.in_(ids or [""])).group_by(DailySummary.patient_id))).all())
    last_reading = dict((await db.execute(select(SpotObservation.patient_id, func.max(SpotObservation.measured_at)).where(
        SpotObservation.clinic_id == clinic, SpotObservation.patient_id.in_(ids or [""])).group_by(SpotObservation.patient_id))).all())
    next_visit = {}
    for appt in (await db.scalars(select(ClinicAppointment).where(
            ClinicAppointment.clinic_id == clinic, ClinicAppointment.patient_id.in_(ids or [""]),
            ClinicAppointment.fhir_status != "cancelled", ClinicAppointment.scheduled_start_utc >= _now())
            .order_by(ClinicAppointment.scheduled_start_utc))).all():
        next_visit.setdefault(appt.patient_id, appt.scheduled_start_utc.isoformat())

    from clinician_agent import above_goal_14d, treated_since
    treated = await treated_since(db, clinic, ids, today - timedelta(days=28))
    rows = []
    for p in patients:
        s = series.get(p.id, {})
        latest = lambda m: (lambda v: None if not v else v[max(v)])(s.get(m, {}))
        week = lambda m: _avg(v for d, v in s.get(m, {}).items() if d >= today - timedelta(days=6))
        syncs = [t for t in (last_sync.get(p.id), last_reading.get(p.id)) if t]
        recent = lambda m: [v for d, v in s.get(m, {}).items() if d > today - timedelta(days=14)]
        sys14, dia14 = _avg(recent("systolic")), _avg(recent("diastolic"))
        preventive = preventive_summary(s, today, open_tasks=task_rows.get(p.id, []),
                                        urgent_open="urgent" in bp_open[p.id], trend_open="trend" in bp_open[p.id],
                                        unread_messages=unread.get(p.id, 0), target=goals[p.id])
        rows.append({
            "patient_id": p.id, "name": p.full_name, "age": p.age, "tags": p.tags or [], "language": p.preferred_language or "en",
            "assigned_clinician_id": p.assigned_clinician_id, "tier": tiers.get(p.id),
            "bp_avg_14d": None if sys14 is None else {"systolic": round(sys14), "diastolic": round(dia14)},
            "bp_days_14d": len(recent("systolic")), **preventive,
            "resting_hr": latest("resting_hr"), "hrv": latest("hrv"), "sleep_minutes": latest("sleep_minutes"),
            "steps_7d": week("steps"), "weight": latest("weight"), "spo2": latest("spo2"),
            "last_data_at": max(syncs).isoformat() if syncs else None,
            "open_alerts": open_bp.get(p.id, 0) + open_rules.get(p.id, 0), "unread_messages": unread.get(p.id, 0),
            "open_tasks": tasks.get(p.id, 0), "next_visit": next_visit.get(p.id),
            # Worklist flag: above goal 14+ days and no treatment change or documented reason in 28 days.
            "needs_treatment_decision": p.id not in treated and len(recent("systolic")) >= 6
                                        and above_goal_14d(s.get("systolic", {}), s.get("diastolic", {}), goals[p.id], today),
        })
    rank = {a: i for i, a in enumerate(ACTION_ORDER)}
    rows.sort(key=lambda r: (rank.get(r["next_action"], len(rank)), -(r["followup_overdue_days"] or 0), r["name"]))
    return {"as_of": today.isoformat(), "patients": rows,
            "columns": {m: {"label": l, "unit": u} for m, (l, u, _) in METRICS.items()}}


class TagsIn(BaseModel):
    tags: List[str] = Field(default_factory=list, max_length=12)


@router.put("/api/v1/doctor/patients/{patient_id}/tags")
async def set_tags(patient_id: str, payload: TagsIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    patient = await _patient(db, patient_id, staff["clinic_id"])
    clean = []
    for tag in payload.tags:
        tag = " ".join(tag.split())[:40]
        if tag and tag.lower() not in (t.lower() for t in clean):
            clean.append(tag)
    patient.tags = clean
    return {"patient_id": patient_id, "tags": clean}


class BPGoalIn(BaseModel):
    systolic: Optional[int] = Field(None, ge=110, le=150)
    diastolic: Optional[int] = Field(None, ge=65, le=95)


@router.put("/api/v1/doctor/patients/{patient_id}/bp-goal")
async def set_bp_goal(patient_id: str, payload: BPGoalIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Set this patient's own home BP goal, or send nulls to go back to the clinic default."""
    staff = require_operator(request)
    patient = await _patient(db, patient_id, staff["clinic_id"])
    if (payload.systolic is None) != (payload.diastolic is None):
        raise HTTPException(422, "Set both numbers, or clear both to use the clinic goal.")
    patient.bp_goal_systolic, patient.bp_goal_diastolic = payload.systolic, payload.diastolic
    goal = (await bp_goal_for(db, staff["clinic_id"], [patient]))[patient.id]
    return {"patient_id": patient_id, "goal": {"systolic": goal[0], "diastolic": goal[1]},
            "individual": payload.systolic is not None}


@router.get("/api/v1/doctor/tags")
async def list_tags(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    counts: Dict[str, int] = defaultdict(int)
    for tags in (await db.scalars(select(Patient.tags).where(Patient.clinic_id == staff["clinic_id"],
                                                             Patient.is_active.is_(True)))).all():
        for tag in tags or []:
            counts[tag] += 1
    return {"tags": [{"tag": t, "patients": n} for t, n in sorted(counts.items(), key=lambda kv: kv[0].lower())]}


# ---------- patient chart ----------

@router.get("/api/v1/doctor/patients/{patient_id}/chart")
async def chart(patient_id: str, request: Request, days: int = 30, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if days not in (7, 14, 30, 90):
        raise HTTPException(422, "Choose 7, 14, 30 or 90 days.")
    clinic, today = staff["clinic_id"], _today()
    patient = await _patient(db, patient_id, clinic)
    series = (await daily_series(db, clinic, [patient_id], today - timedelta(days=max(2 * days - 1, 90)), today)).get(patient_id, {})
    office = (await daily_series(db, clinic, [patient_id], today - timedelta(days=5 * 365), today)).get(patient_id, {})
    metrics = {}
    for metric, (label, unit, _) in METRICS.items():
        values = series.get(metric, {})
        if not values:
            continue
        metrics[metric] = {"label": label, "unit": unit, **period_stats(values, today, days),
                           "series": [{"date": d.isoformat(), "value": v} for d, v in sorted(values.items())
                                      if d > today - timedelta(days=days)]}
    bp_alerts = (await db.scalars(select(BPAlert).where(BPAlert.patient_id == patient_id, BPAlert.clinic_id == clinic)
                                  .order_by(BPAlert.opened_at.desc()).limit(50))).all()
    rule_events = (await db.execute(select(RuleAlertEvent, AlertRule.name).join(AlertRule).where(
        RuleAlertEvent.patient_id == patient_id, RuleAlertEvent.clinic_id == clinic)
        .order_by(RuleAlertEvent.on_date.desc()).limit(50))).all()
    alert_history = sorted(
        [{"id": a.id, "type": "bp_" + a.kind, "name": "Very high BP reading" if a.kind == "urgent" else "14-day BP pattern",
          "status": a.status, "at": a.opened_at.isoformat(), "detail": a.details} for a in bp_alerts]
        + [{"id": e.id, "type": "rule", "name": name, "status": e.status, "at": e.created_at.isoformat(),
            "detail": {"text": e.detail, "value": e.value, "on_date": e.on_date.isoformat()}} for e, name in rule_events],
        key=lambda a: a["at"], reverse=True)
    tasks = (await db.scalars(select(CareTask).where(CareTask.patient_id == patient_id, CareTask.clinic_id == clinic)
                              .order_by(CareTask.status.desc(), CareTask.due_on).limit(50))).all()
    month_start = today.replace(day=1)
    time_rows = (await db.scalars(select(TimeLogEntry).where(TimeLogEntry.patient_id == patient_id,
                                                              TimeLogEntry.clinic_id == clinic)
                                  .order_by(TimeLogEntry.logged_on.desc(), TimeLogEntry.created_at.desc()).limit(100))).all()
    checkins = (await db.scalars(select(PatientDailyCheckIn).where(PatientDailyCheckIn.patient_id == patient_id)
                                 .order_by(PatientDailyCheckIn.log_date.desc()).limit(14))).all()
    visits = (await db.scalars(select(ClinicAppointment).where(
        ClinicAppointment.patient_id == patient_id, ClinicAppointment.clinic_id == clinic,
        ClinicAppointment.scheduled_start_utc >= datetime.combine(today - timedelta(days=90), time.min, _zone()))
        .order_by(ClinicAppointment.scheduled_start_utc))).all()
    return {
        "patient": {"patient_id": patient.id, "name": patient.full_name, "age": patient.age, "tags": patient.tags or [],
                    "assigned_clinician_id": patient.assigned_clinician_id, "language": patient.preferred_language or "en", "enrollment": patient.enrollment or "enrolled",
                    "bp_goal_individual": bool(patient.bp_goal_systolic)},
        # Imported clinic (office) readings, kept apart from home BP. All of them, not only the chart window.
        "office_bp": [{"date": d.isoformat(), "systolic": v, "diastolic": office.get("office_diastolic", {}).get(d)}
                      for d, v in sorted(office.get("office_systolic", {}).items())],
        "preventive": preventive_summary(series, today, open_tasks=[_task(t) for t in tasks if t.status == "open"],
                                         urgent_open=any(a.kind == "urgent" and a.status == "open" for a in bp_alerts),
                                         trend_open=any(a.kind == "trend" and a.status == "open" for a in bp_alerts),
                                         target=(await bp_goal_for(db, clinic, [patient]))[patient.id]),
        "period_days": days, "through": today.isoformat(), "metrics": metrics, "alert_history": alert_history,
        "tasks": [_task(t) for t in tasks],
        "time_log": {"month_minutes": sum(t.minutes for t in time_rows if t.logged_on >= month_start),
                     "entries": [_time(t) for t in time_rows]},
        "journal": [{"date": c.log_date.isoformat(), "energy": c.energy_rating, "stress": c.stress_rating,
                     "symptoms": c.symptoms or [], "lifestyle": c.lifestyle_tags or [], "note": c.free_text_note}
                    for c in checkins],
        "visits": [{"appointment_id": v.id, "start": v.scheduled_start_utc.isoformat(), "visit_type": v.visit_type,
                    "status": v.fhir_status, "clinician_name": v.clinician_name} for v in visits],
    }


@router.get("/api/v1/doctor/patients/{patient_id}/patient-view")
async def view_as_patient(patient_id: str, request: Request, days: int = 30, db: AsyncSession = Depends(get_db)):
    """Exactly what the patient sees in their portal, for staff explaining it on a call."""
    staff = require_operator(request)
    if not 1 <= days <= 90:
        raise HTTPException(422, "Choose between 1 and 90 days.")
    patient = await _patient(db, patient_id, staff["clinic_id"])
    return {"patient_name": patient.full_name, **(await patient_data(db, patient, days))}


# ---------- care tasks ----------

class TaskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    detail: Optional[str] = Field(None, max_length=2000)
    patient_id: Optional[str] = None
    due_on: Optional[date] = None
    assignee_id: Optional[str] = Field(None, max_length=64)
    assignee_name: Optional[str] = Field(None, max_length=160)


def _task(t: CareTask):
    return {"id": t.id, "patient_id": t.patient_id, "title": t.title, "detail": t.detail, "assignee_id": t.assignee_id,
            "assignee_name": t.assignee_name, "due_on": t.due_on.isoformat(), "status": t.status, "source": t.source,
            "created_at": t.created_at.isoformat(), "completed_at": t.completed_at.isoformat() if t.completed_at else None}


@router.get("/api/v1/doctor/tasks")
async def list_tasks(request: Request, scope: Literal["mine", "all"] = "mine", status: Literal["open", "done"] = "open",
                     patient_id: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    query = select(CareTask, Patient.full_name).outerjoin(Patient, Patient.id == CareTask.patient_id).where(
        CareTask.clinic_id == staff["clinic_id"], CareTask.status == status)
    if scope == "mine":
        query = query.where(CareTask.assignee_id == staff["clinician_id"])
    if patient_id:
        query = query.where(CareTask.patient_id == patient_id)
    rows = (await db.execute(query.order_by(CareTask.due_on, CareTask.created_at).limit(200))).all()
    today = _today()
    return {"tasks": [{**_task(t), "patient_name": name, "overdue": t.status == "open" and t.due_on < today}
                      for t, name in rows]}


@router.post("/api/v1/doctor/tasks", status_code=201)
async def create_task(payload: TaskIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if payload.patient_id:
        await _patient(db, payload.patient_id, staff["clinic_id"])
    assignee = payload.assignee_id or staff["clinician_id"]
    task = CareTask(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=payload.patient_id,
                    title=payload.title, detail=payload.detail, assignee_id=assignee,
                    assignee_name=payload.assignee_name or (staff.get("name") if assignee == staff["clinician_id"] else assignee),
                    due_on=payload.due_on or _today(), status="open", source="manual",
                    created_by=staff["clinician_id"], created_at=_now())
    db.add(task)
    await db.flush()
    return _task(task)


@router.post("/api/v1/doctor/tasks/{task_id}/complete")
async def complete_task(task_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    task = await db.get(CareTask, task_id)
    if not task or task.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Task not found.")
    if task.status != "done":
        task.status, task.completed_at, task.completed_by = "done", _now(), staff["clinician_id"]
    return _task(task)


async def notify_due_tasks(db, clinic: str, target_date: date):
    """Morning reminder per assignee: count of open tasks due today or overdue. Counts only."""
    rows = (await db.execute(select(CareTask.assignee_id, func.count()).where(
        CareTask.clinic_id == clinic, CareTask.status == "open", CareTask.due_on <= target_date)
        .group_by(CareTask.assignee_id))).all()
    for assignee, n in rows:
        await db.execute(insert(ClinicianNotification).values(
            id=_hash(clinic, target_date, "tasks", assignee), clinic_id=clinic, clinician_id=assignee, kind="task_due",
            title=f"{n} care task{'s' if n != 1 else ''} due today", body="Open Tasks to review today's follow-ups.",
            link=public_url() + "/tasks", created_at=_now()).on_conflict_do_nothing())
    return len(rows)


# ---------- note templates ----------

class TemplateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    category: Optional[str] = Field(None, max_length=60)
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=8000)
    team_shared: bool = True
    archived: bool = False


def _template(t: NoteTemplate):
    return {"id": t.id, "name": t.name, "category": t.category, "title": t.title, "body": t.body,
            "team_shared": t.team_shared, "archived": t.archived, "author_id": t.author_id,
            "author_name": t.author_name, "updated_at": t.updated_at.isoformat()}


@router.get("/api/v1/doctor/note-templates")
async def list_templates(request: Request, include_archived: bool = False, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    query = select(NoteTemplate).where(NoteTemplate.clinic_id == staff["clinic_id"],
                                       (NoteTemplate.team_shared.is_(True)) | (NoteTemplate.author_id == staff["clinician_id"]))
    if not include_archived:
        query = query.where(NoteTemplate.archived.is_(False))
    return {"templates": [_template(t) for t in (await db.scalars(query.order_by(NoteTemplate.name))).all()]}


@router.post("/api/v1/doctor/note-templates", status_code=201)
async def create_template(payload: TemplateIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    template = NoteTemplate(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], author_id=staff["clinician_id"],
                            author_name=staff.get("name") or staff["clinician_id"], updated_at=_now(), **payload.model_dump())
    db.add(template)
    await db.flush()
    return _template(template)


@router.put("/api/v1/doctor/note-templates/{template_id}")
async def update_template(template_id: str, payload: TemplateIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    template = await db.get(NoteTemplate, template_id)
    if not template or template.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Template not found.")
    if template.author_id != staff["clinician_id"] and staff.get("role") != "admin":
        raise HTTPException(403, "Only the author or a clinic admin can change this template.")
    for key, value in payload.model_dump().items():
        setattr(template, key, value)
    template.updated_at = _now()
    return _template(template)


# ---------- time log ----------

class TimeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    minutes: int = Field(ge=1, le=240)
    activity: Literal["data_review", "call", "message", "visit_prep", "other"] = "data_review"
    note: Optional[str] = Field(None, max_length=500)
    logged_on: Optional[date] = None


def _time(t: TimeLogEntry):
    return {"id": t.id, "logged_on": t.logged_on.isoformat(), "minutes": t.minutes, "activity": t.activity,
            "note": t.note, "staff_name": t.staff_name}


@router.post("/api/v1/doctor/patients/{patient_id}/time-log", status_code=201)
async def log_time(patient_id: str, payload: TimeIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    day = payload.logged_on or _today()
    if day > _today() or day < _today() - timedelta(days=31):
        raise HTTPException(422, "Log time for today or the last 31 days.")
    entry = TimeLogEntry(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id,
                         staff_id=staff["clinician_id"], staff_name=staff.get("name") or staff["clinician_id"],
                         logged_on=day, minutes=payload.minutes, activity=payload.activity, note=payload.note,
                         created_at=_now())
    db.add(entry)
    await db.flush()
    return _time(entry)


# ---------- alert rules ----------

class RuleIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    metric: MetricId
    kind: RuleKind
    value: float = Field(gt=0, lt=100000)
    streak_days: int = Field(1, ge=1, le=14)
    tag: Optional[str] = Field(None, max_length=60)
    notify_role: Role = "care_coordinator"
    create_task: bool = False
    enabled: bool = True


def _rule(r: AlertRule):
    return {"id": r.id, "name": r.name, "metric": r.metric, "metric_label": METRICS[r.metric][0], "unit": METRICS[r.metric][1],
            "kind": r.kind, "value": r.value, "streak_days": r.streak_days, "tag": r.tag, "notify_role": r.notify_role,
            "create_task": r.create_task, "enabled": r.enabled, "updated_at": r.updated_at.isoformat()}


@router.get("/api/v1/doctor/alert-rules")
async def list_rules(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.scalars(select(AlertRule).where(AlertRule.clinic_id == staff["clinic_id"]).order_by(AlertRule.name))).all()
    return {"rules": [_rule(r) for r in rows], "library": RULE_LIBRARY,
            "metrics": [{"id": m, "label": l, "unit": u} for m, (l, u, _) in METRICS.items()]}


@router.post("/api/v1/admin/alert-rules", status_code=201)
async def create_rule(payload: RuleIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    rule = AlertRule(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], created_by=staff["clinician_id"],
                     updated_at=_now(), **payload.model_dump())
    db.add(rule)
    await db.flush()
    return _rule(rule)


@router.put("/api/v1/admin/alert-rules/{rule_id}")
async def update_rule(rule_id: str, payload: RuleIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    rule = await db.get(AlertRule, rule_id)
    if not rule or rule.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Rule not found.")
    for key, value in payload.model_dump().items():
        setattr(rule, key, value)
    rule.updated_at = _now()
    return _rule(rule)


@router.delete("/api/v1/admin/alert-rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    rule = await db.get(AlertRule, rule_id)
    if not rule or rule.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Rule not found.")
    await db.delete(rule)
    return {"status": "deleted"}


@router.get("/api/v1/doctor/rule-alerts")
async def list_rule_alerts(request: Request, status: Literal["open", "acknowledged"] = "open",
                           db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.execute(select(RuleAlertEvent, AlertRule.name, Patient.full_name)
                             .join(AlertRule, AlertRule.id == RuleAlertEvent.rule_id)
                             .join(Patient, Patient.id == RuleAlertEvent.patient_id)
                             .where(RuleAlertEvent.clinic_id == staff["clinic_id"], RuleAlertEvent.status == status)
                             .order_by(RuleAlertEvent.on_date.desc()).limit(200))).all()
    return {"alerts": [{"id": e.id, "rule_id": e.rule_id, "rule_name": rule, "patient_id": e.patient_id,
                        "patient_name": name, "on_date": e.on_date.isoformat(), "value": e.value, "detail": e.detail,
                        "status": e.status} for e, rule, name in rows]}


@router.post("/api/v1/doctor/rule-alerts/{event_id}/acknowledge")
async def acknowledge(event_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    event = await db.get(RuleAlertEvent, event_id)
    if not event or event.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Alert not found.")
    event.status, event.acknowledged_by = "acknowledged", staff["clinician_id"]
    return {"status": "acknowledged"}


def check_rule(rule: AlertRule, values: Dict[date, float], target_date: date):
    """Returns (value on target day, description) if the rule holds on each of the last streak_days days."""
    held = []
    for offset in range(rule.streak_days):
        day = target_date - timedelta(days=offset)
        value = values.get(day)
        if value is None:
            return None
        if rule.kind == "above":
            ok = value > rule.value
        elif rule.kind == "below":
            ok = value < rule.value
        else:
            window = [v for d, v in values.items() if day - timedelta(days=BASELINE_DAYS) <= d < day]
            if len(window) < BASELINE_MIN_DAYS:
                return None
            baseline = mean(window)
            if not baseline:
                return None
            pct = (value - baseline) / baseline * 100
            ok = pct >= rule.value if rule.kind == "baseline_above_pct" else pct <= -rule.value
        if not ok:
            return None
        held.append(value)
    label, unit, _ = METRICS[rule.metric]
    condition = {"above": f"above {rule.value:g} {unit}", "below": f"below {rule.value:g} {unit}",
                 "baseline_above_pct": f"{rule.value:g}% or more above the 21-day baseline",
                 "baseline_below_pct": f"{rule.value:g}% or more below the 21-day baseline"}[rule.kind]
    span = "today" if rule.streak_days == 1 else f"{rule.streak_days} days in a row"
    return held[0], f"{label} {condition}, {span} (latest {held[0]:g} {unit})."


async def evaluate_rules(db, clinic: str, target_date: date):
    rules = (await db.scalars(select(AlertRule).where(AlertRule.clinic_id == clinic, AlertRule.enabled.is_(True)))).all()
    summary = {"rules": len(rules), "fired": 0}
    if not rules:
        return summary
    patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True)))).all()
    longest = max(r.streak_days for r in rules)
    series = await daily_series(db, clinic, [p.id for p in patients],
                                target_date - timedelta(days=BASELINE_DAYS + longest), target_date)
    recipients = {}
    for rule in rules:
        if rule.notify_role not in recipients:
            recipients[rule.notify_role] = await _recipients(db, clinic, rule.notify_role)
        for patient in patients:
            if rule.tag and rule.tag.lower() not in (t.lower() for t in (patient.tags or [])):
                continue
            hit = check_rule(rule, series.get(patient.id, {}).get(rule.metric, {}), target_date)
            if not hit:
                continue
            value, detail = hit
            event_id = _hash("rule", rule.id, patient.id, target_date)
            inserted = await db.scalar(insert(RuleAlertEvent).values(
                id=event_id, clinic_id=clinic, rule_id=rule.id, patient_id=patient.id, on_date=target_date,
                value=value, detail=detail[:300], status="open", created_at=_now())
                .on_conflict_do_nothing().returning(RuleAlertEvent.id))
            if not inserted:
                continue
            summary["fired"] += 1
            for sub in recipients[rule.notify_role]:
                await db.execute(insert(ClinicianNotification).values(
                    id=_hash(event_id, sub.clinician_id), clinic_id=clinic, clinician_id=sub.clinician_id,
                    kind="metric_rule", title=f"{rule.name}: {patient.full_name}", body=detail[:600],
                    link=f"{public_url()}/#patients/{patient.id}", created_at=_now()).on_conflict_do_nothing())
            if rule.create_task:
                db.add(CareTask(id=str(uuid.uuid4()), clinic_id=clinic, patient_id=patient.id,
                                title=f"Review: {rule.name}", detail=detail, assignee_id=patient.assigned_clinician_id,
                                assignee_name=patient.assigned_clinician_id, due_on=target_date, status="open",
                                source=f"rule:{rule.id}"[:40], created_by="herald", created_at=_now()))
    await db.flush()
    return summary
