"""Cohort dashboard: how the clinic's whole panel (or a slice of it) is doing on the preventive metrics.

One screen for the medical director and care coordinators. It leads with blood pressure control
(the share of patients whose 7-day home average is under their goal), then what drives it: reading
adherence, overdue follow-ups, open alerts, wearables, labs, questionnaires and CGM. Every percentage
says what it is out of, and patients without recent data are counted as "no recent readings",
never folded into "at goal". Filters: tag, clinician, age band.

Adherence uses 16 or more reading days out of 30, the bar most remote monitoring programs and studies
use. BP bands follow the 2017 ACC/AHA categories applied to the 7-day home average."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import mean, median
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (AssessmentAssignment, BPAlert, CareTask, DailySummary, GlucoseDaily, LabResult, Patient,
                    RuleAlertEvent, get_db)
from preventive_metrics import STEPS_TARGET, _slope_per_week, _zone, bp_goal_for, daily_series
from workspace_auth import require_operator

router = APIRouter(tags=["Cohorts"])

ADHERENT_DAYS = 16
LAB_MARKERS = {"4548-4": "A1c", "13457-7": "LDL cholesterol", "9318-7": "Urine albumin (UACR)", "33914-3": "eGFR"}
BANDS = ["Normal (under 120/80)", "Elevated (120-129 / under 80)", "Stage 1 (130-139 or 80-89)",
         "Stage 2 (140/90 or higher)", "No readings in 7 days"]


def _pct(part: int, whole: int) -> Optional[float]:
    return round(100 * part / whole, 1) if whole else None


def bp_band(sys_: Optional[float], dia: Optional[float]) -> str:
    if sys_ is None:
        return BANDS[4]
    dia = dia or 0
    if sys_ >= 140 or dia >= 90:
        return BANDS[3]
    if sys_ >= 130 or dia >= 80:
        return BANDS[2]
    if sys_ >= 120:
        return BANDS[1]
    return BANDS[0]


def _week_avg(values: Dict[date, float], end: date) -> Optional[float]:
    window = [v for d, v in values.items() if end - timedelta(days=6) <= d <= end]
    return round(mean(window), 1) if window else None


@router.get("/api/v1/doctor/cohorts/dashboard")
async def dashboard(request: Request, tag: Optional[str] = None, clinician: Optional[str] = None,
                    age_min: Optional[int] = None, age_max: Optional[int] = None, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    clinic = staff["clinic_id"]
    today = datetime.now(_zone()).date()
    if age_min is not None and age_max is not None and age_min > age_max:
        raise HTTPException(422, "The lowest age must be below the highest.")
    query = select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True))
    if clinician:
        query = query.where(Patient.assigned_clinician_id == clinician)
    if age_min is not None:
        query = query.where(Patient.age >= age_min)
    if age_max is not None:
        query = query.where(Patient.age <= age_max)
    patients = (await db.scalars(query.order_by(Patient.full_name))).all()
    if tag:
        patients = [p for p in patients if tag.lower() in (t.lower() for t in (p.tags or []))]
    ids = [p.id for p in patients]
    n = len(patients)
    series = await daily_series(db, clinic, ids, today - timedelta(days=90), today)
    goals = await bp_goal_for(db, clinic, patients)

    # ---------- blood pressure ----------
    bands, at_goal, with_bp, trending_up = Counter(), 0, 0, 0
    reading_days, adherent, rows = [], 0, {}
    for p in patients:
        s = series.get(p.id, {})
        sys_, dia = s.get("systolic", {}), s.get("diastolic", {})
        avg_s, avg_d = _week_avg(sys_, today), _week_avg(dia, today)
        band = bp_band(avg_s, avg_d)
        bands[band] += 1
        goal = goals[p.id]
        ok = None if avg_s is None else avg_s < goal[0] and (avg_d or 0) < goal[1]
        if ok is not None:
            with_bp += 1
            at_goal += ok
        slope = _slope_per_week(sys_, today)
        if slope is not None and slope >= 2:
            trending_up += 1
        days30 = sum(1 for d in sys_ if d > today - timedelta(days=30))
        reading_days.append(days30)
        adherent += days30 >= ADHERENT_DAYS
        last = max(sys_) if sys_ else None
        rows[p.id] = {"patient_id": p.id, "name": p.full_name, "age": p.age, "tags": p.tags or [],
                      "bp_7d": None if avg_s is None else {"systolic": round(avg_s), "diastolic": round(avg_d) if avg_d else None},
                      "goal": {"systolic": goal[0], "diastolic": goal[1]}, "at_goal": ok, "band": band,
                      "trend_per_week": slope, "reading_days_30": days30,
                      "days_since_reading": None if last is None else (today - last).days}

    weekly = []
    for w in range(7, -1, -1):
        end = today - timedelta(days=7 * w)
        have = good = 0
        for p in patients:
            s = series.get(p.id, {})
            a_s, a_d = _week_avg(s.get("systolic", {}), end), _week_avg(s.get("diastolic", {}), end)
            if a_s is None:
                continue
            have += 1
            good += a_s < goals[p.id][0] and (a_d or 0) < goals[p.id][1]
        weekly.append({"week_ending": end.isoformat(), "patients_with_readings": have, "at_goal_pct": _pct(good, have)})

    # ---------- follow-ups and alerts ----------
    count = lambda model, *where: db.execute(select(model.patient_id, func.count()).where(
        model.clinic_id == clinic, model.patient_id.in_(ids or [""]), *where).group_by(model.patient_id))
    overdue = dict((await count(CareTask, CareTask.status == "open", CareTask.due_on < today)).all())
    bp_open = dict((await count(BPAlert, BPAlert.status == "open")).all())
    rule_open = dict((await count(RuleAlertEvent, RuleAlertEvent.status == "open")).all())

    # ---------- wearables ----------
    synced = set((await db.scalars(select(DailySummary.patient_id).where(
        DailySummary.clinic_id == clinic, DailySummary.patient_id.in_(ids or [""]),
        DailySummary.summary_date > today - timedelta(days=7)).distinct())).all())
    step_avgs = [a for a in (_week_avg(series.get(pid, {}).get("steps", {}), today) for pid in ids) if a is not None]

    # ---------- labs (latest confirmed result in the last 12 months) ----------
    lab_rows = (await db.scalars(select(LabResult).where(
        LabResult.clinic_id == clinic, LabResult.patient_id.in_(ids or [""]), LabResult.status == "final",
        LabResult.code.in_(list(LAB_MARKERS)), LabResult.collected_at >= datetime.combine(today - timedelta(days=365),
                                                                                          datetime.min.time(), _zone()))
        .order_by(LabResult.collected_at))).all()
    latest_lab: Dict[tuple, LabResult] = {}
    for r in lab_rows:
        latest_lab[(r.patient_id, r.code)] = r
    labs = []
    for code, label in LAB_MARKERS.items():
        results = [r for (pid, c), r in latest_lab.items() if c == code]
        in_range = sum(1 for r in results if r.flag == "N")
        labs.append({"code": code, "name": label, "patients_tested": len(results), "not_tested_12m": n - len(results),
                     "in_range": in_range, "in_range_pct": _pct(in_range, len(results)),
                     "out_of_range": len(results) - in_range})

    # ---------- questionnaires ----------
    assess = (await db.scalars(select(AssessmentAssignment).where(
        AssessmentAssignment.clinic_id == clinic, AssessmentAssignment.patient_id.in_(ids or [""]),
        AssessmentAssignment.created_at >= datetime.combine(today - timedelta(days=365), datetime.min.time(), _zone()))
        .order_by(AssessmentAssignment.completed_at.asc().nulls_first()))).all()
    phq_latest = {}
    sent = done = late = 0
    for a in assess:
        if a.form_key == "phq9" and a.status == "completed":
            phq_latest[a.patient_id] = a.band
        if a.source in (None, "portal") and a.created_at.date() > today - timedelta(days=90) and a.status != "cancelled":
            sent += 1
            done += a.status == "completed"
            late += a.status == "assigned" and a.due_on < today
    phq_bands = Counter(phq_latest.values())

    # ---------- CGM ----------
    glucose = (await db.scalars(select(GlucoseDaily).where(
        GlucoseDaily.clinic_id == clinic, GlucoseDaily.patient_id.in_(ids or [""]),
        GlucoseDaily.day > today - timedelta(days=14)))).all()
    by_patient = defaultdict(list)
    for g in glucose:
        by_patient[g.patient_id].append(g)
    tir = {pid: sum(g.time_in_range_pct * g.readings for g in gs) / sum(g.readings for g in gs)
           for pid, gs in by_patient.items() if sum(g.readings for g in gs)}

    # ---------- lists with one next step each ----------
    for pid, row in rows.items():
        row.update({"followups_overdue": overdue.get(pid, 0), "open_alerts": bp_open.get(pid, 0) + rule_open.get(pid, 0)})
    above = sorted([r for r in rows.values() if r["at_goal"] is False],
                   key=lambda r: -(r["bp_7d"]["systolic"] - r["goal"]["systolic"]))
    for r in above:
        r["next_step"] = "Review alert" if r["open_alerts"] else "Plan follow-up"
    quiet = sorted([r for r in rows.values() if r["days_since_reading"] is None or r["days_since_reading"] >= 7],
                   key=lambda r: -(r["days_since_reading"] if r["days_since_reading"] is not None else 999))
    for r in quiet:
        r["next_step"] = "Send reminder"

    return {
        "filters": {"tag": tag, "clinician": clinician, "age_min": age_min, "age_max": age_max},
        "through": today.isoformat(), "patients": n,
        "bp": {"patients_with_readings_7d": with_bp, "no_readings_7d": n - with_bp,
               "at_goal": at_goal, "at_goal_pct": _pct(at_goal, with_bp),
               "bands": [{"band": b, "patients": bands.get(b, 0), "pct": _pct(bands.get(b, 0), n)} for b in BANDS],
               "trending_up": trending_up, "weekly_at_goal": weekly},
        "adherence": {"threshold_days": ADHERENT_DAYS, "adherent": adherent, "adherent_pct": _pct(adherent, n),
                      "median_reading_days_30": median(reading_days) if reading_days else None},
        "follow_up": {"patients_overdue": len(overdue), "tasks_overdue": sum(overdue.values()),
                      "patients_with_open_alerts": len(set(bp_open) | set(rule_open))},
        "wearables": {"synced_7d": len(synced), "synced_7d_pct": _pct(len(synced), n),
                      "patients_with_steps": len(step_avgs),
                      "meeting_steps_target": sum(1 for a in step_avgs if a >= STEPS_TARGET),
                      "meeting_steps_target_pct": _pct(sum(1 for a in step_avgs if a >= STEPS_TARGET), len(step_avgs)),
                      "steps_target": STEPS_TARGET},
        "labs": labs,
        "assessments": {"phq9_patients": len(phq_latest),
                        "phq9_bands": [{"band": b, "patients": phq_bands.get(b, 0)} for b in
                                       ("Minimal", "Mild", "Moderate", "Moderately severe", "Severe")],
                        "sent_90d": sent, "completed_90d": done, "completion_pct": _pct(done, sent), "overdue": late},
        "glucose": {"patients_with_cgm": len(tir), "tir_at_least_70": sum(1 for v in tir.values() if v >= 70),
                    "tir_at_least_70_pct": _pct(sum(1 for v in tir.values() if v >= 70), len(tir))},
        "above_goal": above[:50], "no_recent_readings": quiet[:50],
    }
