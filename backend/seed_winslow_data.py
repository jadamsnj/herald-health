import asyncio
import random
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert

from daily_scoring import score_clinic_day
from models import (
    Base,
    ClinicalCallLog,
    DailySummary,
    DailyTriageScore,
    Patient,
    PatientDailyCheckIn,
    SessionLocal,
    engine,
)
from triage_engine import DailyBiometrics, MetricBaseline, score_daily_patient_summary

CLINIC_ID = "clinic_sj_sports_med"
TARGET_DATE = date(2026, 12, 1)
START_DATE = TARGET_DATE - timedelta(days=24)
RACE_DATE = date(2026, 11, 28)

RNG = random.Random(2026)

RUNNER_PROFILES: List[Dict[str, Any]] = [
    {
        "id": "pat_01_drift", "full_name": "Marcus Vance", "age": 46, "phone": "+18565550101",
        "clinician": "dr_patel_01", "provider": "winslow_band_v1", "fda_cleared": True,
        "tags": ["Winslow 5K Cohort", "Hypertension History"],
        "base": {"rhr": 58.0, "hrv": 44.0, "resp": 15.6, "spo2": 96.8, "temp": 0.0, "sleep": 86.0},
        "noise": {"rhr": 1.6, "hrv": 4.2, "resp": 0.45, "spo2": 0.6, "temp": 0.12, "sleep": 3.0},
    },
    {
        "id": "pat_02_acute", "full_name": "Elena Rostova", "age": 54, "phone": "+18565550102",
        "clinician": "dr_patel_01", "provider": "oura", "fda_cleared": True,
        "tags": ["Winslow 5K Cohort", "Sleep Apnea Risk"],
        "base": {"rhr": 62.0, "hrv": 38.0, "resp": 16.2, "spo2": 95.8, "temp": 0.0, "sleep": 83.0},
        "noise": {"rhr": 1.8, "hrv": 3.8, "resp": 0.5, "spo2": 0.7, "temp": 0.15, "sleep": 3.5},
    },
    {
        "id": "pat_03_buffer", "full_name": "Devon Brooks", "age": 29, "phone": "+18565550103",
        "clinician": "dr_chen_02", "provider": "whoop", "fda_cleared": False,
        "tags": ["Winslow 5K Cohort", "Sub-18 5K Pace"],
        "base": {"rhr": 49.0, "hrv": 78.0, "resp": 14.4, "spo2": 97.6, "temp": 0.0, "sleep": 89.0},
        "noise": {"rhr": 1.4, "hrv": 6.0, "resp": 0.4, "spo2": 0.5, "temp": 0.10, "sleep": 2.5},
    },
    {
        "id": "pat_04_watch", "full_name": "Priya Nair", "age": 37, "phone": "+18565550104",
        "clinician": "dr_chen_02", "provider": "fitbit", "fda_cleared": False,
        "tags": ["Winslow 5K Cohort", "Masters Runner"],
        "base": {"rhr": 55.0, "hrv": 54.0, "resp": 15.2, "spo2": 97.0, "temp": 0.0, "sleep": 85.0},
        "noise": {"rhr": 1.5, "hrv": 4.5, "resp": 0.45, "spo2": 0.5, "temp": 0.12, "sleep": 3.0},
    },
    {
        "id": "pat_05_flare", "full_name": "Thomas Gallagher", "age": 42, "phone": "+18565550105",
        "clinician": "dr_patel_01", "provider": "winslow_band_v1", "fda_cleared": True,
        "tags": ["Winslow 5K Cohort", "Prior Nov Viral Flare"],
        "base": {"rhr": 57.0, "hrv": 49.0, "resp": 15.5, "spo2": 96.5, "temp": 0.0, "sleep": 84.0},
        "noise": {"rhr": 1.5, "hrv": 4.0, "resp": 0.4, "spo2": 0.6, "temp": 0.12, "sleep": 3.0},
    },
    {
        "id": "pat_06_stable", "full_name": "Hannah Kim", "age": 33, "phone": "+18565550106",
        "clinician": "dr_chen_02", "provider": "winslow_band_v1", "fda_cleared": True,
        "tags": ["Winslow 5K Cohort", "Control Baseline"],
        "base": {"rhr": 51.0, "hrv": 66.0, "resp": 14.8, "spo2": 97.5, "temp": 0.0, "sleep": 90.0},
        "noise": {"rhr": 0.6, "hrv": 1.8, "resp": 0.2, "spo2": 0.3, "temp": 0.05, "sleep": 1.5},
    },
    {
        "id": "pat_07_newbie", "full_name": "Jordan Alvarez", "age": 26, "phone": "+18565550107",
        "clinician": "dr_chen_02", "provider": "amazfit_zepp", "fda_cleared": False,
        "tags": ["Winslow 5K Cohort", "Late Registration"],
        "base": {"rhr": 60.0, "hrv": 52.0, "resp": 15.9, "spo2": 97.1, "temp": 0.0, "sleep": 82.0},
        "noise": {"rhr": 1.7, "hrv": 4.8, "resp": 0.5, "spo2": 0.5, "temp": 0.12, "sleep": 3.2},
    },
    {
        "id": "pat_08_nosync", "full_name": "Claire Bennett", "age": 49, "phone": "+18565550108",
        "clinician": "dr_patel_01", "provider": "oura", "fda_cleared": False,
        "tags": ["Winslow 5K Cohort"],
        "base": {"rhr": 59.0, "hrv": 41.0, "resp": 16.0, "spo2": 96.4, "temp": 0.0, "sleep": 85.0},
        "noise": {"rhr": 1.6, "hrv": 3.9, "resp": 0.45, "spo2": 0.6, "temp": 0.11, "sleep": 2.8},
    },
]


def generate_day_metrics(profile: Dict[str, Any], current_day: date, day_idx: int, *, rng: random.Random = RNG) -> Dict[str, Any] | None:
    pid = profile["id"]
    b, n = profile["base"], profile["noise"]

    if pid == "pat_07_newbie" and day_idx < 21:
        return None
    if pid == "pat_08_nosync" and current_day == TARGET_DATE:
        return None

    rhr = rng.gauss(b["rhr"], n["rhr"])
    hrv = rng.gauss(b["hrv"], n["hrv"])
    resp = rng.gauss(b["resp"], n["resp"])
    spo2 = min(99.5, rng.gauss(b["spo2"], n["spo2"]))
    temp = rng.gauss(b["temp"], n["temp"])
    sleep_eff = min(98.0, max(60.0, rng.gauss(b["sleep"], n["sleep"])))
    steps = int(rng.gauss(8200, 1800))
    strain = round(rng.uniform(6.5, 11.5), 1)
    high_exertion_prev = False

    if current_day == RACE_DATE:
        steps = int(rng.gauss(14500, 1200))
        strain = round(rng.uniform(17.2, 19.8), 1)
    elif current_day == RACE_DATE + timedelta(days=1):
        high_exertion_prev = True

    if pid == "pat_01_drift" and current_day >= date(2026, 11, 29):
        d = (current_day - date(2026, 11, 29)).days + 1
        rhr, hrv = b["rhr"] + (4.5 + 2.0 * d), b["hrv"] - (8.0 + 3.2 * d)
        resp, temp, sleep_eff = b["resp"] + (1.1 + 0.55 * d), 0.35 + (0.18 * d), 74.0

    if pid == "pat_02_acute" and current_day == TARGET_DATE:
        spo2, resp, rhr = 88.4, b["resp"] + 2.4, b["rhr"] + 5.0

    if pid == "pat_03_buffer" and current_day == TARGET_DATE - timedelta(days=1):
        steps, strain = 17400, 18.9
    if pid == "pat_03_buffer" and current_day == TARGET_DATE:
        high_exertion_prev = True
        rhr, hrv, resp, temp = b["rhr"] + 7.5, b["hrv"] - 22.0, b["resp"] + 1.4, 0.45

    if pid == "pat_04_watch" and current_day in (date(2026, 11, 30), TARGET_DATE):
        rhr, hrv, sleep_eff = b["rhr"] + 3.8, b["hrv"] - 10.5, 75.0

    if pid == "pat_05_flare" and date(2026, 11, 15) <= current_day <= date(2026, 11, 17):
        rhr, hrv, resp, temp = b["rhr"] + 11.0, b["hrv"] - 18.0, b["resp"] + 2.8, 1.1

    return {
        "patient_id": pid,
        "clinic_id": CLINIC_ID,
        "summary_date": current_day,
        "provider": profile["provider"],
        "device_id": f"{profile['provider']}_{pid[-5:]}",
        "fda_cleared_device": profile["fda_cleared"],
        "wear_time_hours": round(rng.uniform(20.5, 23.8), 1),
        "last_sync_utc": datetime.combine(current_day, time(10, 15), tzinfo=timezone.utc),
        "rhr_bpm": round(rhr, 1),
        "hrv_rmssd_ms": round(max(12.0, hrv), 1),
        "resp_rate_brpm": round(resp, 1),
        "spo2_mean_pct": round(spo2, 1),
        "spo2_min_pct": round(spo2 - rng.uniform(2.0, 4.0), 1),
        "skin_temp_delta_c": round(temp, 2),
        "total_sleep_minutes": int(rng.gauss(430, 35)),
        "sleep_efficiency_pct": round(sleep_eff, 1),
        "steps": max(1500, steps),
        "active_strain_score": strain,
        "high_exertion_prev_day": high_exertion_prev,
    }


def generate_checkin_row(pid: str, current_day: date) -> Dict[str, Any]:
    energy, soreness, stress = 4, 2, 2
    symptoms: List[str] = []
    lifestyle: List[str] = []
    note = "Feeling steady."

    if current_day == RACE_DATE + timedelta(days=1):
        soreness = 4
        lifestyle.append("race_effort")
        note = "Calves tight after Winslow 5K."

    if pid == "pat_01_drift" and current_day >= date(2026, 11, 30):
        energy, stress = 2, 4
        symptoms = ["chills", "sore_throat"]
        note = "Woke up sweating with a scratchy throat; no alcohol."
    elif pid == "pat_02_acute" and current_day == TARGET_DATE:
        energy = 2
        symptoms = ["fatigue", "nasal_congestion"]
        note = "Restless breathing overnight."
    elif pid == "pat_03_buffer" and current_day == TARGET_DATE:
        soreness = 4
        lifestyle = ["hard_track_workout"]
        note = "Heavy 400m repeats yesterday evening."
    elif pid == "pat_04_watch" and current_day == TARGET_DATE:
        energy, stress = 3, 4
        lifestyle = ["late_meal", "alcohol"]
        note = "Late dinner and two glasses of wine."

    return {
        "patient_id": pid,
        "clinic_id": CLINIC_ID,
        "log_date": current_day,
        "energy_rating": energy,
        "soreness_rating": soreness,
        "stress_rating": stress,
        "lifestyle_tags": lifestyle,
        "symptoms": symptoms,
        "free_text_note": note,
        "logged_at_utc": datetime.combine(current_day, time(11, 0), tzinfo=timezone.utc),
    }


async def seed_database() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as session:
        async with session.begin():
            await session.execute(delete(Patient).where(Patient.clinic_id == CLINIC_ID))

            patient_rows = [
                {
                    "id": p["id"], "clinic_id": CLINIC_ID, "full_name": p["full_name"],
                    "age": p["age"], "phone_e164": p["phone"],
                    "assigned_clinician_id": p["clinician"], "tags": p["tags"], "is_active": True,
                }
                for p in RUNNER_PROFILES
            ]
            await session.execute(pg_insert(Patient), patient_rows)

            summary_rows: List[Dict[str, Any]] = []
            checkin_rows: List[Dict[str, Any]] = []
            historical_triage_rows: List[Dict[str, Any]] = []

            for p in RUNNER_PROFILES:
                b, n = p["base"], p["noise"]
                approx_baselines = {
                    "rhr_bpm": MetricBaseline(b["rhr"], n["rhr"]),
                    "hrv_rmssd_ms": MetricBaseline(b["hrv"], n["hrv"]),
                    "resp_rate_brpm": MetricBaseline(b["resp"], n["resp"]),
                    "skin_temp_delta_c": MetricBaseline(b["temp"], n["temp"]),
                    "sleep_efficiency_pct": MetricBaseline(b["sleep"], n["sleep"]),
                }
                running_streak, cal_days = 0, 0

                for day_idx in range(25):
                    curr_date = START_DATE + timedelta(days=day_idx)
                    row = generate_day_metrics(p, curr_date, day_idx)
                    if row is None:
                        continue

                    summary_rows.append(row)
                    checkin_rows.append(generate_checkin_row(p["id"], curr_date))
                    cal_days += 1

                    if curr_date < TARGET_DATE:
                        bio = DailyBiometrics(
                            date=curr_date.isoformat(), device_source=row["provider"],
                            rhr_bpm=row["rhr_bpm"], hrv_rmssd_ms=row["hrv_rmssd_ms"],
                            resp_rate_brpm=row["resp_rate_brpm"], spo2_pct=row["spo2_mean_pct"],
                            skin_temp_delta_c=row["skin_temp_delta_c"],
                            sleep_efficiency_pct=row["sleep_efficiency_pct"],
                            wear_time_hours=row["wear_time_hours"],
                        )
                        res = score_daily_patient_summary(
                            today=bio, baselines_21d=approx_baselines,
                            prior_strain_streak_days=running_streak,
                            baseline_days_available=max(14, cal_days) if p["id"] != "pat_07_newbie" else cal_days,
                        )
                        running_streak = res.streak_days
                        headline = res.triggered_reasons[0] if res.triggered_reasons else "Within baseline."
                        historical_triage_rows.append({
                            "patient_id": p["id"], "clinic_id": CLINIC_ID, "summary_date": curr_date,
                            "priority_score": res.priority_score, "tier": res.tier,
                            "streak_days": res.streak_days, "headline_summary": headline[:300],
                            "triggered_reasons": res.triggered_reasons, "metric_z_scores": res.metric_z_scores,
                            "call_status": "COMPLETED" if res.tier == "ACTION_REQUIRED" else "NONE",
                            "cached_ai_summaries": {},
                            "computed_at_utc": datetime.combine(curr_date, time(10, 30), tzinfo=timezone.utc),
                        })

            await session.execute(pg_insert(DailySummary), summary_rows)
            await session.execute(pg_insert(PatientDailyCheckIn), checkin_rows)
            await session.execute(pg_insert(DailyTriageScore), historical_triage_rows)

            call_rows = [
                {
                    "patient_id": "pat_01_drift", "clinician_id": "dr_patel_01",
                    "duration_seconds": 720, "clinical_notes": "Reviewed post-race recovery; monitoring.",
                    "called_at_utc": datetime(2026, 12, 1, 9, 15, tzinfo=timezone.utc),
                },
                {
                    "patient_id": "pat_06_stable", "clinician_id": "dr_chen_02",
                    "duration_seconds": 1320, "clinical_notes": "Monthly wellness review complete.",
                    "called_at_utc": datetime(2026, 12, 1, 9, 45, tzinfo=timezone.utc),
                },
            ]
            await session.execute(pg_insert(ClinicalCallLog), call_rows)
            await score_clinic_day(session, CLINIC_ID, TARGET_DATE)

    await engine.dispose()
    print(f"Seeded {len(patient_rows)} runners, {len(summary_rows)} daily summaries, "
          f"{len(checkin_rows)} patient check-ins, and {len(call_rows)} call logs.")


if __name__ == "__main__":
    asyncio.run(seed_database())
