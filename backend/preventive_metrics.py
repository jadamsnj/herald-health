"""Preventive metrics, ranked for the primary-care blood pressure pathway (see docs/preventive-metrics.md).

First screen: home BP 7-day average vs target, days overdue on a clinician follow-up, 14-21 day BP trend
and day-to-day variability. One tap away: reading adherence, resting HR vs personal baseline, weight
trajectory, steps vs 7,000. HRV and vendor recovery scores stay in the background and never drive rank.

Missing data is its own state ("No readings for N days"), never shown as normal."""
import os
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from statistics import mean, pstdev
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select

from models import DailySummary, GlucoseDaily, SpotObservation

BP_TARGET = (130, 80)
STEPS_TARGET = 7000


def _zone():
    return ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))


async def bp_goal_for(db, clinic: str, patients):
    """{patient_id: (systolic, diastolic)}: the patient's own goal, else the clinic default, else 130/80."""
    from bp_alerts import clinic_config
    cfg = await clinic_config(db, clinic)
    default = (int(cfg.goal_systolic), int(cfg.goal_diastolic))
    return {p.id: (p.bp_goal_systolic, p.bp_goal_diastolic) if p.bp_goal_systolic and p.bp_goal_diastolic else default
            for p in patients}


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 1) if values else None


# metric id -> (label, unit, DailySummary column or None for home readings)
METRICS: Dict[str, tuple] = {
    "systolic": ("Systolic BP (daily average)", "mmHg", None),
    "diastolic": ("Diastolic BP (daily average)", "mmHg", None),
    "weight": ("Weight", "as reported", None),
    "resting_hr": ("Resting heart rate", "bpm", "rhr_bpm"),
    "hrv": ("Heart rate variability", "ms", "hrv_rmssd_ms"),
    "sleep_minutes": ("Total sleep", "min", "total_sleep_minutes"),
    "steps": ("Steps", "steps", "steps"),
    "spo2": ("Blood oxygen", "%", "spo2_mean_pct"),
    "resp_rate": ("Respiratory rate", "breaths/min", "resp_rate_brpm"),
    "skin_temp_delta": ("Skin temperature change", "°C", "skin_temp_delta_c"),
    "glucose_mean": ("Glucose (daily average, CGM)", "mg/dL", None),
    "glucose_tir": ("Glucose time in range 70-180 (CGM)", "%", None),
}


# ---------- daily metric series ----------

async def daily_series(db, clinic: str, patient_ids: List[str], start: date, end: date):
    """{patient_id: {metric: {date: value}}} for start..end inclusive, local clinic days."""
    zone = _zone()
    series: Dict[str, Dict[str, Dict[date, float]]] = defaultdict(lambda: defaultdict(dict))
    if not patient_ids:
        return series
    rows = (await db.scalars(select(DailySummary).where(
        DailySummary.clinic_id == clinic, DailySummary.patient_id.in_(patient_ids),
        DailySummary.summary_date >= start, DailySummary.summary_date <= end))).all()
    for row in rows:
        for metric, (_, _, column) in METRICS.items():
            if column and getattr(row, column) is not None:
                series[row.patient_id][metric][row.summary_date] = float(getattr(row, column))
    obs = (await db.scalars(select(SpotObservation).where(
        SpotObservation.clinic_id == clinic, SpotObservation.patient_id.in_(patient_ids),
        SpotObservation.measured_at >= datetime.combine(start, time.min, zone),
        SpotObservation.measured_at < datetime.combine(end + timedelta(days=1), time.min, zone))
        .order_by(SpotObservation.measured_at))).all()
    bp = defaultdict(lambda: defaultdict(list))
    for o in obs:
        day = o.measured_at.astimezone(zone).date()
        kind = o.observation.get("kind")
        if kind == "blood_pressure":
            bp[o.patient_id][day].append((o.observation["systolic"], o.observation["diastolic"]))
        elif kind == "office_blood_pressure":  # imported clinic readings: kept apart from home BP
            series[o.patient_id]["office_systolic"][day] = float(o.observation["systolic"])
            series[o.patient_id]["office_diastolic"][day] = float(o.observation["diastolic"])
        elif kind == "weight" and o.observation.get("weight") is not None:
            series[o.patient_id]["weight"][day] = float(o.observation["weight"])  # last reading of the day
    for pid, days in bp.items():
        for day, readings in days.items():
            series[pid]["systolic"][day] = round(mean(r[0] for r in readings), 1)
            series[pid]["diastolic"][day] = round(mean(r[1] for r in readings), 1)
    glucose = (await db.scalars(select(GlucoseDaily).where(
        GlucoseDaily.clinic_id == clinic, GlucoseDaily.patient_id.in_(patient_ids),
        GlucoseDaily.day >= start, GlucoseDaily.day <= end))).all()
    for g in glucose:
        series[g.patient_id]["glucose_mean"][g.day] = g.mean_mg_dl
        series[g.patient_id]["glucose_tir"][g.day] = g.time_in_range_pct
    return series


def period_stats(values: Dict[date, float], end: date, days: int):
    current = [v for d, v in values.items() if end - timedelta(days=days - 1) <= d <= end]
    prior = [v for d, v in values.items() if end - timedelta(days=2 * days - 1) <= d <= end - timedelta(days=days)]
    cur, prev = _avg(current), _avg(prior)
    latest_day = max(values) if values else None
    return {"latest": None if latest_day is None else {"date": latest_day.isoformat(), "value": values[latest_day]},
            "average": cur, "previous_average": prev, "days_with_data": len(current),
            "change_pct": round((cur - prev) / prev * 100, 1) if cur is not None and prev else None,
            "min": min(current) if current else None, "max": max(current) if current else None}


def period_stats(values: Dict[date, float], end: date, days: int):
    current = [v for d, v in values.items() if end - timedelta(days=days - 1) <= d <= end]
    prior = [v for d, v in values.items() if end - timedelta(days=2 * days - 1) <= d <= end - timedelta(days=days)]
    cur, prev = _avg(current), _avg(prior)
    latest_day = max(values) if values else None
    return {"latest": None if latest_day is None else {"date": latest_day.isoformat(), "value": values[latest_day]},
            "average": cur, "previous_average": prev, "days_with_data": len(current),
            "change_pct": round((cur - prev) / prev * 100, 1) if cur is not None and prev else None,
            "min": min(current) if current else None, "max": max(current) if current else None}


def _slope_per_week(values: Dict[date, float], end: date, days: int = 21, min_days: int = 7) -> Optional[float]:
    points = [((d - end).days, v) for d, v in values.items() if end - timedelta(days=days - 1) <= d <= end]
    if len(points) < min_days:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    mx, my = mean(xs), mean(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    return None if not denom else round(sum((x - mx) * (y - my) for x, y in points) / denom * 7, 1)


def _change(values: Dict[date, float], end: date, days: int) -> Optional[float]:
    window = sorted((d, v) for d, v in values.items() if end - timedelta(days=days) <= d <= end)
    if len(window) < 2 or (window[-1][0] - window[0][0]).days < days // 3:
        return None
    return round(window[-1][1] - window[0][1], 1)


def preventive_summary(series: Dict[str, Dict[date, float]], today: date, *, open_tasks=(), urgent_open=False,
                       trend_open=False, unread_messages=0, target=BP_TARGET) -> dict:
    """The ranked metrics for one patient, plus one suggested next action (a verb)."""
    sys_, dia = series.get("systolic", {}), series.get("diastolic", {})
    week = [d for d in sys_ if d > today - timedelta(days=7)]
    bp_7d = None if not week else {"systolic": round(mean(sys_[d] for d in week)),
                                   "diastolic": round(mean(dia[d] for d in week if d in dia)) if any(d in dia for d in week) else None,
                                   "days": len(week)}
    at_target = None if not bp_7d else bp_7d["systolic"] < target[0] and (bp_7d["diastolic"] or 0) < target[1]
    slope = _slope_per_week(sys_, today)
    recent = [v for d, v in sys_.items() if d > today - timedelta(days=14)]
    last_bp = max(sys_) if sys_ else None
    days_since = None if last_bp is None else (today - last_bp).days
    overdue = [(today - date.fromisoformat(t["due_on"])).days for t in open_tasks
               if date.fromisoformat(t["due_on"]) < today]
    rhr = series.get("resting_hr", {})
    rhr_latest = max(rhr) if rhr else None
    rhr_base = [v for d, v in rhr.items() if rhr_latest and rhr_latest - timedelta(days=21) <= d < rhr_latest]
    rhr_vs = (round((rhr[rhr_latest] - mean(rhr_base)) / mean(rhr_base) * 100, 1)
              if rhr_latest and len(rhr_base) >= 7 and mean(rhr_base) else None)
    steps = _avg(v for d, v in series.get("steps", {}).items() if d > today - timedelta(days=7))
    weight = series.get("weight", {})

    summary = {
        "bp_7d": bp_7d, "bp_target": {"systolic": target[0], "diastolic": target[1]}, "bp_at_target": at_target,
        "bp_trend_per_week": slope,
        "bp_trend": None if slope is None else ("up" if slope >= 2 else "down" if slope <= -2 else "flat"),
        "bp_variability_sd": round(pstdev(recent), 1) if len(recent) >= 4 else None,
        "reading_days_30": sum(1 for d in sys_ if d > today - timedelta(days=30)),
        "days_since_reading": days_since,
        "followups_overdue": len(overdue), "followup_overdue_days": max(overdue) if overdue else 0,
        "resting_hr_vs_baseline_pct": rhr_vs,
        "weight_change_30d": _change(weight, today, 30), "weight_change_90d": _change(weight, today, 90),
        "steps_7d": steps, "steps_target": STEPS_TARGET,
    }
    if urgent_open:
        action, why = "Call", "Very high reading is open."
    elif days_since is None:
        action, why = "Remind to measure", "No home blood pressure readings yet."
    elif bp_7d and not at_target and (trend_open or summary["bp_trend"] == "up"):
        action, why = "Book visit", f"7-day average {bp_7d['systolic']}/{bp_7d['diastolic']} is above target and rising."
    elif bp_7d and bp_7d["days"] < 3 and not at_target:
        action, why = "Confirm reading", "Above target on fewer than 3 days this week."
    elif unread_messages:
        action, why = "Reply", f"{unread_messages} unread message{'s' if unread_messages > 1 else ''}."
    elif overdue:
        action, why = "Close follow-up", f"Follow-up {max(overdue)} day{'s' if max(overdue) > 1 else ''} overdue."
    elif days_since >= 7:
        action, why = "Remind to measure", f"No readings for {days_since} days."
    elif bp_7d and not at_target:
        action, why = "Review", f"7-day average {bp_7d['systolic']}/{bp_7d['diastolic']} is above target."
    else:
        action, why = None, "On track."
    summary["next_action"], summary["next_action_why"] = action, why
    return summary
