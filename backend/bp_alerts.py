"""Blood pressure follow-up alerts for the primary-care pathway.

Two kinds, both for clinician review (not a diagnosis, not a treatment recommendation):
- urgent: a single reading at or above the very-high threshold pages on-call staff right away.
- trend: the 14-day home pattern is elevated or rising. Care coordinators get a soft in-app ping,
  then one reminder per day while the pattern persists. It closes when the pattern clears or staff resolve it.

Default thresholds follow the American Heart Association categories (severe >= 180/120; stage 1
starts at 130/80). Each clinic can override them with WINSLOW_BP_ALERT_CONFIG (JSON)."""
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from delivery import enabled as delivery_enabled, enqueue
from models import BPAlert, ClinicianNotification, DigestSubscription, Patient, SpotObservation, get_db
from workspace_auth import public_url, require_operator

router = APIRouter(prefix="/api/v1/doctor/alerts", tags=["Blood pressure alerts"])


@dataclass(frozen=True)
class AlertConfig:
    urgent_systolic: float = 180
    urgent_diastolic: float = 120
    trend_window_days: int = 14
    trend_min_days: int = 6
    elevated_mean_systolic: float = 130
    elevated_mean_diastolic: float = 80
    rising_slope_mmhg_per_day: float = 0.5
    rising_half_delta_mmhg: float = 5
    goal_systolic: float = 130     # the clinic's default home BP goal; a clinician can set one per patient
    goal_diastolic: float = 80


def config(overrides: dict | None = None) -> AlertConfig:
    """Defaults, then WINSLOW_BP_ALERT_CONFIG (JSON), then the clinic's own saved settings."""
    known = AlertConfig.__dataclass_fields__
    merged = {}
    for source in (json.loads(os.getenv("WINSLOW_BP_ALERT_CONFIG") or "{}"), overrides or {}):
        merged.update({k: v for k, v in source.items() if k in known})
    return AlertConfig(**merged)


async def clinic_config(db, clinic: str) -> AlertConfig:
    from models import ClinicProfile
    profile = await db.get(ClinicProfile, clinic)
    return config(profile.bp_alert_config if profile else None)


def _zone():
    return ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))


def _id(*parts) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()


async def _recipients(db, clinic, role):
    rows = (await db.scalars(select(DigestSubscription).where(DigestSubscription.clinic_id == clinic))).all()
    chosen = [r for r in rows if (r.role or "clinician") == role]
    return chosen or list(rows)


async def _notify(db, clinic, clinician_id, key, kind, title, body, patient_id):
    await db.execute(insert(ClinicianNotification).values(
        id=_id(*key, clinician_id), clinic_id=clinic, clinician_id=clinician_id, kind=kind, title=title,
        body=body, link=f"{public_url()}/#patients/{patient_id}", created_at=datetime.now(timezone.utc))
        .on_conflict_do_nothing())


# ---------- urgent: evaluated as each reading is recorded ----------

# No clinic may set its very-high threshold below this, so lower readings skip the settings lookup.
URGENT_FLOOR = (160, 100)


async def on_blood_pressure(db, patient, observation_id: str, payload: dict):
    systolic, diastolic = payload.get("systolic"), payload.get("diastolic")
    if systolic is None or diastolic is None or (systolic < URGENT_FLOOR[0] and diastolic < URGENT_FLOOR[1]):
        return None
    cfg = await clinic_config(db, patient.clinic_id)
    if systolic < cfg.urgent_systolic and diastolic < cfg.urgent_diastolic:
        return None
    alert_id = _id("urgent", observation_id)
    inserted = await db.scalar(insert(BPAlert).values(
        id=alert_id, clinic_id=patient.clinic_id, patient_id=patient.id, kind="urgent", status="open",
        opened_at=datetime.now(timezone.utc), last_notified_on=datetime.now(_zone()).date(),
        details={"systolic": systolic, "diastolic": diastolic, "measured_at": payload.get("measured_at"),
                 "source": payload.get("source"), "thresholds": [cfg.urgent_systolic, cfg.urgent_diastolic]})
        .on_conflict_do_nothing().returning(BPAlert.id))
    if not inserted:
        return alert_id
    title = f"Very high BP reading: {patient.full_name}"
    body = (f"{systolic:g}/{diastolic:g} mmHg reported. At or above the clinic's very-high threshold "
            f"({cfg.urgent_systolic:g}/{cfg.urgent_diastolic:g}). Review and contact the patient.")
    on_call = await _recipients(db, patient.clinic_id, "on_call")
    for sub in on_call:
        await _notify(db, patient.clinic_id, sub.clinician_id, ("urgent", alert_id), "bp_urgent", title, body, patient.id)
    # Page by text without patient details; the link requires sign-in.
    phones = {s.phone_e164 for s in on_call if s.phone_e164 and "sms" in (s.channels or [])}
    if os.getenv("WINSLOW_ONCALL_PHONE"):
        phones.add(os.environ["WINSLOW_ONCALL_PHONE"])
    if delivery_enabled():
        for phone in sorted(phones):
            await enqueue(db, f"bp-urgent:{alert_id}:{phone}", "sms", phone, "Herald Health urgent BP",
                          f"Herald Health: a very high blood pressure reading needs review now. Sign in: {public_url()}/#alerts",
                          expires_at=datetime.now(timezone.utc) + timedelta(hours=2))
    return alert_id


# ---------- trend: evaluated once a day by the morning pipeline ----------

def _slope(days, values):
    if len(days) < 2:
        return 0.0
    mx, my = mean(days), mean(values)
    denom = sum((x - mx) ** 2 for x in days)
    return sum((x - mx) * (y - my) for x, y in zip(days, values)) / denom if denom else 0.0


def assess_trend(daily: dict[date, tuple[float, float]], end: date, cfg: AlertConfig):
    """daily maps clinic-local day -> (mean systolic, mean diastolic). Returns None when there is too
    little data to judge, otherwise the reasons (possibly empty) and the numbers behind them."""
    if len(daily) < cfg.trend_min_days:
        return None
    days = sorted(daily)
    offsets = [(d - end).days for d in days]
    sys_vals, dia_vals = [daily[d][0] for d in days], [daily[d][1] for d in days]
    half = end - timedelta(days=cfg.trend_window_days // 2)
    early = [daily[d][0] for d in days if d <= half]
    late = [daily[d][0] for d in days if d > half]
    stats = {"days_with_readings": len(days), "first_day": days[0].isoformat(), "last_day": days[-1].isoformat(),
             "mean_systolic": round(mean(sys_vals), 1), "mean_diastolic": round(mean(dia_vals), 1),
             "systolic_slope_per_day": round(_slope(offsets, sys_vals), 2),
             "half_delta_systolic": round(mean(late) - mean(early), 1) if early and late else None}
    reasons = []
    if stats["mean_systolic"] >= cfg.elevated_mean_systolic or stats["mean_diastolic"] >= cfg.elevated_mean_diastolic:
        reasons.append(f"{cfg.trend_window_days}-day home average {stats['mean_systolic']:.0f}/{stats['mean_diastolic']:.0f} mmHg "
                       f"is at or above {cfg.elevated_mean_systolic:g}/{cfg.elevated_mean_diastolic:g}.")
    if (stats["systolic_slope_per_day"] >= cfg.rising_slope_mmhg_per_day and stats["half_delta_systolic"] is not None
            and stats["half_delta_systolic"] >= cfg.rising_half_delta_mmhg):
        reasons.append(f"Systolic rising about {stats['systolic_slope_per_day']:g} mmHg/day; second-week average is "
                       f"{stats['half_delta_systolic']:g} mmHg above the first week.")
    return reasons, stats


async def _daily_means(db, clinic, end, cfg):
    zone = _zone()
    start = end - timedelta(days=cfg.trend_window_days - 1)
    rows = (await db.execute(select(SpotObservation.patient_id, SpotObservation.measured_at, SpotObservation.observation)
                             .where(SpotObservation.clinic_id == clinic,
                                    SpotObservation.measured_at >= datetime.combine(start, time.min, zone),
                                    SpotObservation.measured_at < datetime.combine(end + timedelta(days=1), time.min, zone)))).all()
    readings: dict[str, dict[date, list[tuple[float, float]]]] = {}
    for patient_id, measured_at, obs in rows:
        if obs.get("kind") != "blood_pressure":
            continue
        day = measured_at.astimezone(zone).date()
        readings.setdefault(patient_id, {}).setdefault(day, []).append((obs["systolic"], obs["diastolic"]))
    return {pid: {d: (mean(v[0] for v in vals), mean(v[1] for v in vals)) for d, vals in days.items()}
            for pid, days in readings.items()}


async def evaluate_trends(db, clinic: str, target_date: date):
    cfg = await clinic_config(db, clinic)
    patients = {p.id: p for p in (await db.scalars(select(Patient).where(
        Patient.clinic_id == clinic, Patient.is_active.is_(True)))).all()}
    means = await _daily_means(db, clinic, target_date, cfg)
    open_alerts = {a.patient_id: a for a in (await db.scalars(select(BPAlert).where(
        BPAlert.clinic_id == clinic, BPAlert.kind == "trend", BPAlert.status == "open").with_for_update())).all()}
    coordinators = await _recipients(db, clinic, "care_coordinator")
    summary = {"opened": 0, "reminded": 0, "cleared": 0}
    for patient_id, patient in patients.items():
        outcome = assess_trend(means.get(patient_id, {}), target_date, cfg)
        alert = open_alerts.get(patient_id)
        if outcome is None:
            continue  # not enough readings: leave any open alert as it is
        reasons, stats = outcome
        if not reasons:
            if alert:
                alert.status, alert.resolved_at, alert.resolved_by = "resolved", datetime.now(timezone.utc), "pattern_cleared"
                summary["cleared"] += 1
            continue
        if alert is None:
            alert = BPAlert(id=_id("trend", patient_id, target_date), clinic_id=clinic, patient_id=patient_id,
                            kind="trend", status="open", opened_at=datetime.now(timezone.utc), details={})
            db.add(alert)
            kind, title = "bp_trend", f"BP trend to review: {patient.full_name}"
            summary["opened"] += 1
        elif alert.last_notified_on == target_date:
            continue
        else:
            kind, title = "bp_trend_reminder", f"Reminder, BP trend continues: {patient.full_name}"
            summary["reminded"] += 1
        alert.details = {"reasons": reasons, **stats, "as_of": target_date.isoformat(), "thresholds": asdict(cfg)}
        alert.last_notified_on = target_date
        body = " ".join(reasons) + f" Based on {stats['days_with_readings']} days of readings."
        for sub in coordinators:
            await _notify(db, clinic, sub.clinician_id, (kind, alert.id, target_date), kind, title, body, patient_id)
    await db.flush()
    return summary


# ---------- API ----------

@router.get("")
async def list_alerts(request: Request, status: str = "open", db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.execute(select(BPAlert, Patient.full_name).join(Patient, Patient.id == BPAlert.patient_id)
                             .where(BPAlert.clinic_id == staff["clinic_id"], BPAlert.status == status)
                             .order_by(BPAlert.kind.desc(), BPAlert.opened_at.desc()).limit(200))).all()
    return {"alerts": [{"id": a.id, "patient_id": a.patient_id, "patient_name": name, "kind": a.kind,
                        "status": a.status, "opened_at": a.opened_at, "last_notified_on": a.last_notified_on,
                        "details": a.details} for a, name in rows]}


@router.post("/{alert_id}/resolve")
async def resolve_alert(alert_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    alert = await db.get(BPAlert, alert_id, with_for_update=True)
    if not alert or alert.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Alert not found.")
    if alert.status == "open":
        alert.status, alert.resolved_at, alert.resolved_by = "resolved", datetime.now(timezone.utc), staff["clinician_id"]
    return {"status": alert.status, "resolved_by": alert.resolved_by}
