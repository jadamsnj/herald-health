"""Assessments: questionnaires the clinic sends to patients and patients answer in their portal.

Library (in code, versioned with the app):
- PHQ-2 and PHQ-9 (depression) and GAD-7 (anxiety). Developed by Drs. Spitzer, Williams, Kroenke and
  colleagues with an educational grant from Pfizer; no permission is required to reproduce or use them.
- AUDIT-C (alcohol), from the WHO AUDIT, public domain.
- Herald forms written for the blood pressure pathway: home BP technique check, hypertension intake,
  lifestyle check-in, sleep check (snoring and stopped breathing point to sleep apnea, a common cause of
  hard-to-control blood pressure).
Each clinic chooses which library forms its staff can send (admin setting; empty means all).

Past results: staff can file a questionnaire the patient already did elsewhere (on paper, in the EHR) with
its date and score or answers, optionally with the scanned form, or import many at once from a CSV. Filed
results join the same score trends, review queue, chart and visit prep as portal answers.
Clinics can add their own forms (admin only). Licensed instruments (PROMIS, MMAS-8, Epworth, STOP-Bang)
are not included until the clinic confirms its license.

Safety: a PHQ-9 item 9 answer above "Not at all", or an intake answer reporting urgent symptoms now,
raises an urgent flag. On-call staff are notified at once (in-app and browser push, no patient details in
the push), a same-day task goes to the patient's clinician, and the patient sees crisis resources
immediately. Scores and bands are shown to staff for review; they are screening results, not a diagnosis."""
import csv
import hashlib
import io
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bp_alerts import _recipients
from clinic_admin import require_admin
from delivery import enabled as delivery_enabled, enqueue
from patient_language import lang_of, localize_form, t
from models import (AssessmentAssignment, AssessmentForm, CareTask, ClinicianNotification, ClinicProfile, Patient,
                    PatientDocument, PatientExternalId, get_db)
from patient_access import PatientDB, patient_session
from patient_portal import _zone
from workspace_auth import public_url, require_operator

router = APIRouter(tags=["Assessments"])

FREQ = [{"value": 0, "label": "Not at all"}, {"value": 1, "label": "Several days"},
        {"value": 2, "label": "More than half the days"}, {"value": 3, "label": "Nearly every day"}]
YES_NO = [{"value": 1, "label": "Yes"}, {"value": 0, "label": "No"}]
PHQ_STEM = "Over the last 2 weeks, how often have you been bothered by any of the following problems?"
PHQ9_ITEMS = [
    "Little interest or pleasure in doing things",
    "Feeling down, depressed, or hopeless",
    "Trouble falling or staying asleep, or sleeping too much",
    "Feeling tired or having little energy",
    "Poor appetite or overeating",
    "Feeling bad about yourself — or that you are a failure or have let yourself or your family down",
    "Trouble concentrating on things, such as reading the newspaper or watching television",
    "Moving or speaking so slowly that other people could have noticed? Or the opposite — being so fidgety "
    "or restless that you have been moving around a lot more than usual",
    "Thoughts that you would be better off dead or of hurting yourself in some way",
]
GAD7_ITEMS = [
    "Feeling nervous, anxious, or on edge", "Not being able to stop or control worrying",
    "Worrying too much about different things", "Trouble relaxing",
    "Being so restless that it is hard to sit still", "Becoming easily annoyed or irritable",
    "Feeling afraid, as if something awful might happen",
]
DIFFICULTY = {"id": "difficulty", "type": "choice", "required": False, "scored": False,
              "text": "If you checked off any problems, how difficult have these problems made it for you to do your "
                      "work, take care of things at home, or get along with other people?",
              "options": [{"value": 0, "label": "Not difficult at all"}, {"value": 1, "label": "Somewhat difficult"},
                          {"value": 2, "label": "Very difficult"}, {"value": 3, "label": "Extremely difficult"}]}


def _freq(prefix, items, stem):
    return [{"id": f"{prefix}{i + 1}", "type": "choice", "required": True, "scored": True, "stem": stem,
             "text": text, "options": FREQ} for i, text in enumerate(items)]


URGENT_SYMPTOMS = ["Chest pain", "Shortness of breath", "Severe headache", "Vision changes",
                   "Weakness or numbness", "Trouble speaking"]
CRISIS_TEXT = ("If you are thinking about hurting yourself, call or text 988 (Suicide & Crisis Lifeline) now, "
               "or call 911. Your care team has been told and will reach out to you.")
SYMPTOM_TEXT = ("Call 911 now if you have chest pain, trouble breathing, weakness, or trouble speaking. "
                "Your care team has been told.")

LIBRARY: Dict[str, Dict[str, Any]] = {
    "phq2": {"name": "PHQ-2 depression screen", "category": "Mood", "minutes": 1, "version": "1",
             "description": "Two-question depression screen. A score of 3 or more suggests following up with the PHQ-9.",
             "questions": _freq("phq", PHQ9_ITEMS[:2], PHQ_STEM),
             "bands": [(0, 2, "Negative screen"), (3, 6, "Positive screen: consider PHQ-9")]},
    "phq9": {"name": "PHQ-9 depression", "category": "Mood", "minutes": 3, "version": "1",
             "description": "Nine-question depression severity measure, with a question on self-harm.",
             "questions": _freq("phq", PHQ9_ITEMS, PHQ_STEM) + [DIFFICULTY],
             "bands": [(0, 4, "Minimal"), (5, 9, "Mild"), (10, 14, "Moderate"), (15, 19, "Moderately severe"),
                       (20, 27, "Severe")],
             "urgent": [{"question": "phq9", "min": 1, "flag": "self_harm", "patient_text": CRISIS_TEXT, "patient_key": "assessment.crisis"}]},
    "gad7": {"name": "GAD-7 anxiety", "category": "Mood", "minutes": 2, "version": "1",
             "description": "Seven-question anxiety severity measure.",
             "questions": _freq("gad", GAD7_ITEMS, "Over the last 2 weeks, how often have you been bothered by the following problems?")
             + [DIFFICULTY],
             "bands": [(0, 4, "Minimal"), (5, 9, "Mild"), (10, 14, "Moderate"), (15, 21, "Severe")]},
    "auditc": {"name": "AUDIT-C alcohol use", "category": "Lifestyle", "minutes": 1, "version": "1",
               "description": "Three questions on alcohol use. Positive at 3 or more for women, 4 or more for men.",
               "questions": [
                   {"id": "a1", "type": "choice", "required": True, "scored": True,
                    "text": "How often do you have a drink containing alcohol?",
                    "options": [{"value": 0, "label": "Never"}, {"value": 1, "label": "Monthly or less"},
                                {"value": 2, "label": "2-4 times a month"}, {"value": 3, "label": "2-3 times a week"},
                                {"value": 4, "label": "4 or more times a week"}]},
                   {"id": "a2", "type": "choice", "required": True, "scored": True,
                    "text": "How many standard drinks containing alcohol do you have on a typical day?",
                    "options": [{"value": 0, "label": "1 or 2"}, {"value": 1, "label": "3 or 4"},
                                {"value": 2, "label": "5 or 6"}, {"value": 3, "label": "7 to 9"},
                                {"value": 4, "label": "10 or more"}]},
                   {"id": "a3", "type": "choice", "required": True, "scored": True,
                    "text": "How often do you have six or more drinks on one occasion?",
                    "options": [{"value": 0, "label": "Never"}, {"value": 1, "label": "Less than monthly"},
                                {"value": 2, "label": "Monthly"}, {"value": 3, "label": "Weekly"},
                                {"value": 4, "label": "Daily or almost daily"}]}],
               "bands": [(0, 2, "Negative"), (3, 3, "Positive for women"), (4, 12, "Positive")]},
    "bp_technique": {"name": "Home blood pressure technique check", "category": "Blood pressure", "minutes": 2, "version": "1",
                     "description": "Six yes/no questions on how the patient measures. The score is the number of steps done right.",
                     "questions": [{"id": f"t{i + 1}", "type": "choice", "required": True, "scored": True, "text": t,
                                    "options": YES_NO} for i, t in enumerate([
                                        "Do you sit quietly for 5 minutes before you measure?",
                                        "Is your back supported and are your feet flat on the floor?",
                                        "Is your arm resting on a table at about the level of your heart?",
                                        "Is the cuff on bare skin, not over a sleeve?",
                                        "Do you skip coffee, exercise and smoking for 30 minutes before measuring?",
                                        "Do you take 2 readings, about 1 minute apart, each time?"])],
                     "bands": [(0, 3, "Needs coaching"), (4, 5, "Mostly right"), (6, 6, "All steps right")]},
    "htn_intake": {"name": "Blood pressure program intake", "category": "Blood pressure", "minutes": 4, "version": "1",
                   "description": "Starting point for the home blood pressure program: history, medicines, habits, symptoms now.",
                   "questions": [
                       {"id": "symptoms_now", "type": "multi", "required": True,
                        "text": "Do you have any of these right now?",
                        "options": [{"value": s, "label": s} for s in URGENT_SYMPTOMS] + [{"value": "none", "label": "None of these"}]},
                       {"id": "diagnosed", "type": "choice", "required": True,
                        "text": "Has a doctor ever told you that you have high blood pressure?",
                        "options": [{"value": "yes", "label": "Yes"}, {"value": "no", "label": "No"}, {"value": "unsure", "label": "Not sure"}]},
                       {"id": "medicines", "type": "text", "required": False,
                        "text": "Which blood pressure medicines do you take, and how often? (Leave blank if none.)"},
                       {"id": "missed_doses", "type": "number", "required": False, "min": 0, "max": 7,
                        "text": "In the last 7 days, on how many days did you miss a blood pressure medicine?"},
                       {"id": "history", "type": "multi", "required": False,
                        "text": "Have you ever had any of these?",
                        "options": [{"value": v, "label": v} for v in ["Heart attack", "Stroke", "Kidney disease", "Diabetes",
                                                                         "Heart failure", "Sleep apnea", "None of these"]]},
                       {"id": "smoking", "type": "choice", "required": True, "text": "Do you smoke or vape?",
                        "options": [{"value": "never", "label": "Never"}, {"value": "former", "label": "I used to"},
                                    {"value": "current", "label": "Yes, now"}]},
                       {"id": "cuff", "type": "text", "required": False,
                        "text": "What blood pressure cuff do you use at home? (Brand, if you know it.)"}],
                   "urgent": [{"question": "symptoms_now", "any_except": "none", "flag": "urgent_symptoms",
                               "patient_text": SYMPTOM_TEXT, "patient_key": "assessment.symptoms"}]},
    "lifestyle": {"name": "Lifestyle check-in", "category": "Lifestyle", "minutes": 2, "version": "1",
                  "description": "Salt, movement, sleep and stress in plain words. Not scored.",
                  "questions": [
                      {"id": "salt", "type": "choice", "required": True,
                       "text": "How often do you eat salty foods (chips, deli meat, canned soup, fast food)?",
                       "options": [{"value": "rarely", "label": "Rarely"}, {"value": "weekly", "label": "A few times a week"},
                                   {"value": "daily", "label": "Every day"}]},
                      {"id": "active_days", "type": "number", "required": True, "min": 0, "max": 7,
                       "text": "On how many days last week did you walk or exercise for at least 30 minutes?"},
                      {"id": "sleep_hours", "type": "number", "required": True, "min": 0, "max": 16,
                       "text": "About how many hours do you sleep on a usual night?"},
                      {"id": "stress", "type": "scale", "required": True, "min": 0, "max": 10,
                       "text": "How stressed have you felt this week? (0 = not at all, 10 = extremely)"}]},
    "sleep_check": {"name": "Sleep check", "category": "Sleep", "minutes": 2, "version": "1",
                    "description": "Sleep length, quality and sleep apnea warning signs. The score counts warning signs (0-4); "
                                   "2 or more suggests asking about a sleep study.",
                    "questions": [
                        {"id": "hours", "type": "number", "required": True, "min": 0, "max": 16,
                         "text": "About how many hours do you sleep on a usual night?"},
                        {"id": "quality", "type": "choice", "required": True, "text": "How well do you usually sleep?",
                         "options": [{"value": "good", "label": "Well"}, {"value": "fair", "label": "Okay"},
                                     {"value": "poor", "label": "Poorly"}]},
                        {"id": "snore", "type": "choice", "required": True, "scored": True,
                         "text": "Do you snore loudly, or has someone told you that you do?", "options": YES_NO},
                        {"id": "stop_breathing", "type": "choice", "required": True, "scored": True,
                         "text": "Has anyone seen you stop breathing or choke or gasp while you sleep?", "options": YES_NO},
                        {"id": "sleepy", "type": "choice", "required": True, "scored": True,
                         "text": "Do you often feel tired or sleepy during the day, even after a full night's sleep?",
                         "options": YES_NO},
                        {"id": "doze_driving", "type": "choice", "required": True, "scored": True,
                         "text": "Have you nodded off while driving or sitting still in the last month?", "options": YES_NO}],
                    "bands": [(0, 1, "Few warning signs"), (2, 4, "Sleep apnea warning signs: consider a sleep study")]},
}


# ---------- form lookup, validation and scoring ----------

async def get_form(db, clinic: str, key: str) -> Dict[str, Any]:
    if key in LIBRARY:
        return {"key": key, "source": "library", **LIBRARY[key]}
    if key.startswith("custom:"):
        form = await db.get(AssessmentForm, key.split(":", 1)[1])
        if form and form.clinic_id == clinic:
            return {"key": key, "source": "clinic", "name": form.name, "description": form.description,
                    "category": "Clinic form", "minutes": max(1, len(form.questions) // 3), "version": form.updated_at.isoformat(),
                    "questions": form.questions, "scored": form.scored, "bands": [], "archived": form.archived}
    raise HTTPException(404, "Questionnaire not found.")


def validate_answers(form, answers: Dict[str, Any]) -> Dict[str, Any]:
    clean = {}
    for q in form["questions"]:
        value = answers.get(q["id"])
        if value in (None, "", []):
            if q.get("required"):
                raise HTTPException(422, f"Please answer: {q['text']}")
            continue
        allowed = [o["value"] for o in q.get("options", [])]
        if q["type"] == "choice" and value not in allowed:
            raise HTTPException(422, f"Choose one of the answers for: {q['text']}")
        if q["type"] == "multi":
            if not isinstance(value, list) or any(v not in allowed for v in value):
                raise HTTPException(422, f"Choose from the answers for: {q['text']}")
            if any(str(v).startswith("none") or str(v).startswith("None") for v in value) and len(value) > 1:
                raise HTTPException(422, f"'None of these' can't be chosen with other answers: {q['text']}")
        if q["type"] in ("number", "scale"):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not q.get("min", 0) <= value <= q.get("max", 10000):
                raise HTTPException(422, f"Enter a number from {q.get('min', 0)} to {q.get('max', 10000)} for: {q['text']}")
        if q["type"] == "text":
            value = str(value).strip()[:1000]
        clean[q["id"]] = value
    return clean


def score(form, answers):
    scored = [q for q in form["questions"] if q.get("scored") and q["type"] in ("choice", "scale")]
    if not scored or (form.get("source") == "clinic" and not form.get("scored")):
        return None, None
    total = float(sum(answers.get(q["id"], 0) for q in scored if isinstance(answers.get(q["id"]), (int, float))))
    band = next((label for lo, hi, label in form.get("bands", []) if lo <= total <= hi), None)
    return total, band


def urgent_flags(form, answers):
    flags = []
    for rule in form.get("urgent", []):
        value = answers.get(rule["question"])
        if "min" in rule and isinstance(value, (int, float)) and value >= rule["min"]:
            flags.append(rule)
        if "any_except" in rule and isinstance(value, list) and any(v != rule["any_except"] for v in value):
            flags.append(rule)
    return flags


def _hash(*parts):
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc)


def _assignment(a: AssessmentAssignment, include_answers=False):
    out = {"id": a.id, "patient_id": a.patient_id, "form_key": a.form_key, "form_name": a.form_name,
           "due_on": a.due_on.isoformat(), "repeat_every_days": a.repeat_every_days, "status": a.status,
           "assigned_by_name": a.assigned_by_name, "created_at": a.created_at.isoformat(),
           "completed_at": a.completed_at.isoformat() if a.completed_at else None,
           "score": a.score, "band": a.band, "flags": a.flags or [],
           "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
           "source": a.source or "portal", "source_note": a.source_note, "document_id": a.document_id}
    if include_answers:
        out["answers"] = a.answers or {}
    return out


def _public_form(form):
    return {k: form[k] for k in ("key", "name", "description", "category", "minutes", "questions") if k in form} | {
        "scored": bool(form.get("bands")) or bool(form.get("scored")), "source": form["source"]}


# ---------- staff ----------

@router.get("/api/v1/doctor/assessments/forms")
async def list_forms(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    custom = (await db.scalars(select(AssessmentForm).where(AssessmentForm.clinic_id == staff["clinic_id"],
                                                            AssessmentForm.archived.is_(False))
                               .order_by(AssessmentForm.name))).all()
    enabled = await enabled_library(db, staff["clinic_id"])
    forms = [_public_form({"key": k, "source": "library", **v}) for k, v in LIBRARY.items() if k in enabled]
    forms += [_public_form(await get_form(db, staff["clinic_id"], f"custom:{f.id}")) for f in custom]
    return {"forms": forms}


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z0-9_]{1,32}$")
    text: str = Field(min_length=3, max_length=400)
    type: Literal["choice", "multi", "number", "scale", "text"]
    required: bool = True
    scored: bool = False
    options: List[Dict[str, Any]] = Field(default_factory=list, max_length=12)
    min: Optional[float] = None
    max: Optional[float] = None

    @model_validator(mode="after")
    def check(self):
        if self.type in ("choice", "multi"):
            if len(self.options) < 2 or any(set(o) != {"value", "label"} for o in self.options):
                raise ValueError("Choice questions need at least 2 options, each with a value and a label.")
        if self.type == "scale" and (self.min is None or self.max is None or self.min >= self.max):
            raise ValueError("Scale questions need a min below the max.")
        return self


class FormIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    questions: List[QuestionIn] = Field(min_length=1, max_length=40)
    scored: bool = False


@router.post("/api/v1/admin/assessments/forms", status_code=201)
async def create_form(payload: FormIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    if len({q.id for q in payload.questions}) != len(payload.questions):
        raise HTTPException(422, "Each question needs its own id.")
    form = AssessmentForm(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], name=payload.name,
                          description=payload.description, questions=[q.model_dump(exclude_none=True) for q in payload.questions],
                          scored=payload.scored, created_by=staff["clinician_id"], updated_at=_now())
    db.add(form)
    await db.flush()
    return _public_form(await get_form(db, staff["clinic_id"], f"custom:{form.id}"))


class AssignIn(BaseModel):
    form_key: str = Field(max_length=64)
    due_on: Optional[date] = None
    repeat_every_days: Optional[int] = Field(None, ge=7, le=365)
    notify_patient: bool = True


async def _patient(db, patient_id, clinic) -> Patient:
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic,
                                                    Patient.is_active.is_(True)))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return patient


async def _text_patient(db, patient, assignment):
    """Tells the patient a questionnaire is waiting. No form name or health detail in the text."""
    if not delivery_enabled() or not patient.phone_e164:
        return False
    try:
        async with db.begin_nested():
            await enqueue(db, f"assessment:{assignment.id}", "sms", patient.phone_e164, "Herald Health",
                          t(lang_of(patient), "sms.assessment", link=public_url() + "/portal"),
                          expires_at=_now() + timedelta(days=3))
        return True
    except HTTPException:
        return False


@router.post("/api/v1/doctor/patients/{patient_id}/assessments", status_code=201)
async def assign(patient_id: str, payload: AssignIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    patient = await _patient(db, patient_id, staff["clinic_id"])
    form = await get_form(db, staff["clinic_id"], payload.form_key)
    if form.get("archived"):
        raise HTTPException(409, "This questionnaire is archived.")
    if form["source"] == "library" and payload.form_key not in await enabled_library(db, staff["clinic_id"]):
        raise HTTPException(409, "Your clinic has turned this questionnaire off. An admin can turn it on in Settings.")
    open_same = await db.scalar(select(AssessmentAssignment.id).where(
        AssessmentAssignment.patient_id == patient_id, AssessmentAssignment.form_key == payload.form_key,
        AssessmentAssignment.status == "assigned"))
    if open_same:
        raise HTTPException(409, "This patient already has this questionnaire waiting.")
    today = datetime.now(_zone()).date()
    a = AssessmentAssignment(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id,
                             form_key=payload.form_key, form_name=form["name"], due_on=payload.due_on or today + timedelta(days=3),
                             repeat_every_days=payload.repeat_every_days, status="assigned", assigned_by=staff["clinician_id"],
                             assigned_by_name=staff.get("name") or staff["clinician_id"], created_at=_now(), answers={}, flags=[])
    db.add(a)
    await db.flush()
    texted = await _text_patient(db, patient, a) if payload.notify_patient else False
    return {**_assignment(a), "patient_texted": texted}


@router.get("/api/v1/doctor/patients/{patient_id}/assessments")
async def patient_assessments(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(select(AssessmentAssignment).where(
        AssessmentAssignment.patient_id == patient_id, AssessmentAssignment.clinic_id == staff["clinic_id"])
        .order_by(AssessmentAssignment.created_at.desc()))).all()
    trends: Dict[str, List] = {}
    for a in sorted(rows, key=lambda r: r.completed_at or r.created_at):
        if a.status == "completed" and a.score is not None:
            trends.setdefault(a.form_key, []).append({"date": a.completed_at.date().isoformat(), "score": a.score, "band": a.band})
    return {"assessments": [_assignment(a) for a in rows], "score_trends": trends}


@router.get("/api/v1/doctor/assessments/{assignment_id}")
async def assessment_detail(assignment_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    a = await db.get(AssessmentAssignment, assignment_id)
    if not a or a.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Questionnaire not found.")
    form = await get_form(db, staff["clinic_id"], a.form_key)
    request.state.patient_id = a.patient_id  # access log
    return {**_assignment(a, include_answers=True), "form": _public_form(form)}


@router.post("/api/v1/doctor/assessments/{assignment_id}/review")
async def mark_reviewed(assignment_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    a = await db.get(AssessmentAssignment, assignment_id)
    if not a or a.clinic_id != staff["clinic_id"] or a.status != "completed":
        raise HTTPException(404, "Completed questionnaire not found.")
    a.reviewed_by, a.reviewed_at = staff["clinician_id"], a.reviewed_at or _now()
    return _assignment(a)


@router.post("/api/v1/doctor/assessments/{assignment_id}/cancel")
async def cancel(assignment_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    a = await db.get(AssessmentAssignment, assignment_id)
    if not a or a.clinic_id != staff["clinic_id"] or a.status != "assigned":
        raise HTTPException(404, "Waiting questionnaire not found.")
    a.status = "cancelled"
    return _assignment(a)


@router.get("/api/v1/doctor/assessments")
async def to_review(request: Request, db: AsyncSession = Depends(get_db)):
    """Completed and not yet reviewed, flagged first: the clinic's review queue."""
    staff = require_operator(request)
    rows = (await db.execute(select(AssessmentAssignment, Patient.full_name).join(
        Patient, Patient.id == AssessmentAssignment.patient_id).where(
        AssessmentAssignment.clinic_id == staff["clinic_id"], AssessmentAssignment.status == "completed",
        AssessmentAssignment.reviewed_at.is_(None)).order_by(AssessmentAssignment.completed_at.desc()).limit(200))).all()
    items = [{**_assignment(a), "patient_name": name} for a, name in rows]
    items.sort(key=lambda i: (not i["flags"],))
    return {"to_review": items}


# ---------- patient ----------

@router.get("/api/v1/patient/assessments")
async def my_assessments(db: PatientDB, patient=Depends(patient_session)):
    rows = (await db.scalars(select(AssessmentAssignment).where(
        AssessmentAssignment.patient_id == patient.id, AssessmentAssignment.status == "assigned")
        .order_by(AssessmentAssignment.due_on))).all()
    out = []
    for a in rows:
        form = localize_form(await get_form(db, patient.clinic_id, a.form_key), lang_of(patient))
        out.append({"id": a.id, "name": form["name"], "minutes": form.get("minutes", 2), "due_on": a.due_on.isoformat(),
                    "questions": len(form["questions"])})
    return {"waiting": out}


@router.get("/api/v1/patient/assessments/{assignment_id}")
async def my_form(assignment_id: str, db: PatientDB, patient=Depends(patient_session)):
    a = await db.get(AssessmentAssignment, assignment_id)
    if not a or a.patient_id != patient.id or a.status != "assigned":
        raise HTTPException(404, "This questionnaire isn't waiting for you.")
    form = localize_form(await get_form(db, patient.clinic_id, a.form_key), lang_of(patient))
    return {"id": a.id, "name": form["name"], "minutes": form.get("minutes", 2),
            "questions": [{k: q[k] for k in ("id", "text", "type", "required", "options", "min", "max", "stem") if k in q}
                          for q in form["questions"]]}


class AnswersIn(BaseModel):
    answers: Dict[str, Any]


@router.post("/api/v1/patient/assessments/{assignment_id}")
async def submit(assignment_id: str, payload: AnswersIn, db: PatientDB, patient=Depends(patient_session)):
    a = await db.scalar(select(AssessmentAssignment).where(AssessmentAssignment.id == assignment_id)
                        .with_for_update())
    if not a or a.patient_id != patient.id or a.status != "assigned":
        raise HTTPException(404, "This questionnaire isn't waiting for you.")
    form = await get_form(db, patient.clinic_id, a.form_key)
    answers = validate_answers(form, payload.answers)
    total, band = score(form, answers)
    flags = urgent_flags(form, answers)
    a.answers, a.score, a.band, a.flags = answers, total, band, [f["flag"] for f in flags]
    a.status, a.completed_at = "completed", _now()

    link = f"{public_url()}/#patients/{patient.id}"
    if flags:
        for sub in await _recipients(db, patient.clinic_id, "on_call"):
            await db.execute(insert(ClinicianNotification).values(
                id=_hash("assess_urgent", a.id, sub.clinician_id), clinic_id=patient.clinic_id, clinician_id=sub.clinician_id,
                kind="assessment_urgent", title=f"Urgent questionnaire answer: {patient.full_name}",
                body=f"{a.form_name}: an answer needs prompt follow-up. Contact the patient today.",
                link=link, created_at=_now()).on_conflict_do_nothing())
        db.add(CareTask(id=str(uuid.uuid4()), clinic_id=patient.clinic_id, patient_id=patient.id,
                        title=f"Contact today: urgent answer on {a.form_name}", detail=", ".join(a.flags),
                        assignee_id=patient.assigned_clinician_id, assignee_name=patient.assigned_clinician_id,
                        due_on=datetime.now(_zone()).date(), status="open", source=f"assessment:{a.id}"[:40],
                        created_by="herald", created_at=_now()))
    # The assigning staff member and the patient's clinician see every completed questionnaire.
    for clinician in {a.assigned_by, patient.assigned_clinician_id}:
        await db.execute(insert(ClinicianNotification).values(
            id=_hash("assess_done", a.id, clinician), clinic_id=patient.clinic_id, clinician_id=clinician,
            kind="assessment_completed", title=f"{a.form_name} completed: {patient.full_name}",
            body=(f"Score {total:g} ({band})." if total is not None else "Answers ready to review.")
            + (" Includes an urgent answer." if flags else ""), link=link, created_at=_now()).on_conflict_do_nothing())
    if a.repeat_every_days:
        db.add(AssessmentAssignment(
            id=str(uuid.uuid4()), clinic_id=a.clinic_id, patient_id=a.patient_id, form_key=a.form_key, form_name=a.form_name,
            due_on=datetime.now(_zone()).date() + timedelta(days=a.repeat_every_days), repeat_every_days=a.repeat_every_days,
            status="assigned", assigned_by=a.assigned_by, assigned_by_name=a.assigned_by_name, created_at=_now(),
            answers={}, flags=[]))
    await db.flush()
    # Patients get thanks and, where needed, safety instructions; never their score band.
    return {"status": "completed",
            "message": t(lang_of(patient), "assessment.thanks"),
            "urgent_instructions": [t(lang_of(patient), f["patient_key"]) for f in flags]}


# ---------- clinic library choice ----------

async def enabled_library(db, clinic: str) -> List[str]:
    profile = await db.get(ClinicProfile, clinic)
    chosen = [k for k in (profile.enabled_assessments if profile else []) or [] if k in LIBRARY]
    return chosen or list(LIBRARY)


class LibraryIn(BaseModel):
    enabled: List[str] = Field(max_length=50)


@router.get("/api/v1/admin/assessments/library")
async def get_library(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_admin(request)
    enabled = set(await enabled_library(db, staff["clinic_id"]))
    return {"library": [{**_public_form({"key": k, "source": "library", **v}), "enabled": k in enabled}
                        for k, v in LIBRARY.items()]}


@router.put("/api/v1/admin/assessments/library")
async def set_library(payload: LibraryIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Choose which library questionnaires staff can send. An empty list turns every one back on."""
    staff = require_admin(request)
    unknown = [k for k in payload.enabled if k not in LIBRARY]
    if unknown:
        raise HTTPException(422, f"Unknown questionnaires: {', '.join(unknown)}")
    profile = await db.get(ClinicProfile, staff["clinic_id"], with_for_update=True)
    if not profile:
        raise HTTPException(404, "This clinic network has not been provisioned. Run provision_clinic.py.")
    profile.enabled_assessments = list(dict.fromkeys(payload.enabled))
    profile.updated_at = _now()
    return await get_library(request, db)


# ---------- past results filed by staff ----------

MAX_SCAN = 10 * 1024 * 1024
SCAN_TYPES = {"application/pdf": b"%PDF", "image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG"}


def _doc_cipher():
    key = os.getenv("WINSLOW_DOCUMENT_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        return Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_DOCUMENT_KEY before uploading files.") from error


def _completed_at(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time().replace(hour=12), _zone())


def _score_from_total(form, total):
    """A total typed from a paper form: must fit the form's scale; the band comes from the score."""
    bands = form.get("bands") or []
    if not bands:
        raise HTTPException(422, f"{form['name']} has no score. Enter the answers instead.")
    top = max(hi for _, hi, _ in bands)
    if not 0 <= total <= top:
        raise HTTPException(422, f"A {form['name']} score must be between 0 and {top:g}.")
    return float(total), next((label for lo, hi, label in bands if lo <= total <= hi), None)


async def file_result(db, staff, patient: Patient, form, *, completed_on: date, answers=None, total=None,
                      note=None, source="recorded"):
    if completed_on > datetime.now(_zone()).date():
        raise HTTPException(422, "The date can't be in the future.")
    if answers:
        clean = validate_answers(form, answers)
        total, band = score(form, clean)
        flags = [f["flag"] for f in urgent_flags(form, clean)]
    elif total is not None:
        clean, flags = {}, []
        total, band = _score_from_total(form, total)
    else:
        raise HTTPException(422, "Enter the score or the answers.")
    a = AssessmentAssignment(
        id=str(uuid.uuid4()), clinic_id=patient.clinic_id, patient_id=patient.id, form_key=form["key"],
        form_name=form["name"], due_on=completed_on, status="completed", assigned_by=staff["clinician_id"],
        assigned_by_name=staff.get("name") or staff["clinician_id"], created_at=_now(),
        completed_at=_completed_at(completed_on), answers=clean, score=total, band=band, flags=flags,
        source=source, source_note=(note or "")[:300] or None)
    # The person filing it has seen it. A safety answer still goes to the review queue so it gets a second look.
    if not flags:
        a.reviewed_by, a.reviewed_at = staff["clinician_id"], _now()
    db.add(a)
    return a


class RecordIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    form_key: str = Field(max_length=64)
    completed_on: date
    total_score: Optional[float] = Field(None, ge=0, le=1000)
    answers: Optional[Dict[str, Any]] = None
    note: Optional[str] = Field(None, max_length=300)


@router.post("/api/v1/doctor/patients/{patient_id}/assessments/record", status_code=201)
async def record_past(patient_id: str, payload: RecordIn, request: Request, db: AsyncSession = Depends(get_db)):
    """File a questionnaire the patient already completed (paper, EHR, another program)."""
    staff = require_operator(request)
    patient = await _patient(db, patient_id, staff["clinic_id"])
    form = await get_form(db, staff["clinic_id"], payload.form_key)
    a = await file_result(db, staff, patient, form, completed_on=payload.completed_on, answers=payload.answers,
                          total=payload.total_score, note=payload.note)
    await db.flush()
    return _assignment(a)


@router.post("/api/v1/doctor/assessments/{assignment_id}/document", status_code=201)
async def attach_scan(assignment_id: str, request: Request, file: UploadFile = File(...),
                      db: AsyncSession = Depends(get_db)):
    """Attach the scanned form (PDF, JPEG or PNG, up to 10 MB) to a filed result."""
    staff = require_operator(request)
    a = await db.get(AssessmentAssignment, assignment_id)
    if not a or a.clinic_id != staff["clinic_id"] or a.status != "completed":
        raise HTTPException(404, "Completed questionnaire not found.")
    content = await file.read(MAX_SCAN + 1)
    if len(content) > MAX_SCAN:
        raise HTTPException(413, "Files must be 10 MB or smaller.")
    kind = next((t for t, magic in SCAN_TYPES.items() if content.startswith(magic)), None)
    if not kind:
        raise HTTPException(422, "Upload a PDF, JPEG or PNG.")
    doc = PatientDocument(id=str(uuid.uuid4()), clinic_id=a.clinic_id, patient_id=a.patient_id, kind="assessment",
                          filename=os.path.basename(file.filename or "form")[:200], content_type=kind,
                          encrypted_content=_doc_cipher().encrypt(content), size_bytes=len(content),
                          uploaded_by=staff["clinician_id"], uploaded_at=_now())
    db.add(doc)
    a.document_id = doc.id
    request.state.patient_id = a.patient_id
    return {"document_id": doc.id, "filename": doc.filename, "size_bytes": doc.size_bytes}


@router.get("/api/v1/doctor/patient-documents/{document_id}/file")
async def get_scan(document_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    doc = await db.get(PatientDocument, document_id)
    if not doc or doc.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "File not found.")
    request.state.patient_id = doc.patient_id
    return Response(_doc_cipher().decrypt(doc.encrypted_content), media_type=doc.content_type,
                    headers={"Content-Disposition": f'inline; filename="{doc.filename}"', "Cache-Control": "no-store"})


FORM_ALIASES = {"phq9": "phq9", "phq-9": "phq9", "phq2": "phq2", "phq-2": "phq2", "gad7": "gad7", "gad-7": "gad7",
                "auditc": "auditc", "audit-c": "auditc", "sleep": "sleep_check", "sleep_check": "sleep_check",
                "bp_technique": "bp_technique"}


@router.post("/api/v1/doctor/assessments/import")
async def import_csv(request: Request, file: UploadFile = File(...), preview: bool = Form(True),
                     db: AsyncSession = Depends(get_db)):
    """Import past results from a spreadsheet (CSV). Columns: patient_id or mrn, form (PHQ-9, GAD-7, ...),
    completed_on (YYYY-MM-DD or MM/DD/YYYY), score; optional item columns (phq1..phq9, gad1..gad7) and note.
    Patients are matched by Herald id or by MRN, never by name. preview=true checks every row and saves nothing."""
    staff = require_operator(request)
    clinic = staff["clinic_id"]
    raw = await file.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "Keep the file under 2 MB (about 20,000 rows).")
    try:
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error) as error:
        raise HTTPException(422, "Save the spreadsheet as CSV (UTF-8) and try again.") from error
    if not rows:
        raise HTTPException(422, "The file has no rows.")
    rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]
    if not ({"patient_id", "mrn"} & set(rows[0])) or not {"form", "completed_on"} <= set(rows[0]):
        raise HTTPException(422, "Columns needed: patient_id or mrn, form, completed_on, and score or item answers.")
    mrns = {r["mrn"] for r in rows if r.get("mrn")}
    by_mrn = {}
    if mrns:
        for ext in (await db.scalars(select(PatientExternalId).where(PatientExternalId.clinic_id == clinic,
                                                                    PatientExternalId.value.in_(mrns)))).all():
            by_mrn.setdefault(ext.value, set()).add(ext.patient_id)
    patients = {p.id: p for p in (await db.scalars(select(Patient).where(Patient.clinic_id == clinic,
                                                                         Patient.is_active.is_(True)))).all()}
    existing = {(a.patient_id, a.form_key, a.completed_at.astimezone(_zone()).date()) for a in (await db.scalars(
        select(AssessmentAssignment).where(AssessmentAssignment.clinic_id == clinic,
                                           AssessmentAssignment.status == "completed"))).all()}
    ok, skipped = [], []
    for n, r in enumerate(rows, start=2):  # row 1 is the header
        try:
            if r.get("patient_id"):
                patient = patients.get(r["patient_id"])
            else:
                match = by_mrn.get(r.get("mrn", ""), set())
                if len(match) > 1:
                    raise ValueError("MRN matches more than one patient")
                patient = patients.get(next(iter(match))) if match else None
            if not patient:
                raise ValueError("Patient not found (match by Herald id or MRN)")
            key = FORM_ALIASES.get(r["form"].lower().replace(" ", ""), r["form"])
            form = await get_form(db, clinic, key)
            text = r["completed_on"]
            day = (date.fromisoformat(text) if "-" in text
                   else datetime.strptime(text, "%m/%d/%Y").date())
            if (patient.id, key, day) in existing:
                raise ValueError("Already on file for this date")
            items = {q["id"]: int(r[q["id"]]) for q in form["questions"] if r.get(q["id"], "") != ""
                     and q["type"] in ("choice", "scale")}
            total = float(r["score"]) if r.get("score") else None
            if preview:
                if items:
                    validate_answers(form, items)
                elif total is not None:
                    _score_from_total(form, total)
                else:
                    raise ValueError("Enter the score or the item answers")
                if day > datetime.now(_zone()).date():
                    raise ValueError("The date can't be in the future")
            else:
                async with db.begin_nested():
                    await file_result(db, staff, patient, form, completed_on=day, answers=items or None, total=total,
                                      note=r.get("note") or f"Imported from {file.filename or 'spreadsheet'}", source="imported")
            existing.add((patient.id, key, day))
            ok.append({"row": n, "patient_id": patient.id, "form": form["name"], "completed_on": day.isoformat()})
        except HTTPException as error:
            skipped.append({"row": n, "reason": error.detail})
        except (ValueError, KeyError) as error:
            skipped.append({"row": n, "reason": str(error) or "Couldn't read this row"})
    return {"preview": preview, "ready" if preview else "imported": len(ok), "rows": ok, "skipped": skipped}
