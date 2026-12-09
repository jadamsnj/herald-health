"""Add twenty synthetic patients to an existing Herald Health demo database."""
import asyncio
import os
import random
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from daily_scoring import score_clinic_day
from models import DailySummary, Patient, PatientDailyCheckIn, SessionLocal, engine
from seed_winslow_data import RUNNER_PROFILES, TARGET_DATE, generate_checkin_row, generate_day_metrics
from workspace_auth import clinic_id, demo_mode

PATIENT_NAMES = (
    "Avery Brooks", "Cameron Ellis", "Morgan Reed", "Jamie Park", "Reese Walker",
    "Samira Cole", "Quinn Santos", "Riley Shaw", "Jordan Blake", "Tessa Lin",
    "Sienna Reed", "Drew Mercer", "Robin Wells", "Marin Price", "Rory Chen",
    "Alex Rivera", "Taylor Quinn", "Emery Grant", "Nora Flynn", "Kai Sutton",
)


def scenario(index):
    if index <= 8:
        return "stable"
    if index <= 13:
        return "watch"
    if index <= 16:
        return "action"
    if index <= 18:
        return "missing"
    return "short"


def synthetic_measurements(index, patient_id, clinic, report_date):
    template = RUNNER_PROFILES[(index - 1) % len(RUNNER_PROFILES)]
    profile = {**template, "id": patient_id}
    variant = scenario(index)
    summaries, checkins = [], []
    rng = random.Random(4200 + index)
    for day_index in range(25):
        day = report_date - timedelta(days=24 - day_index)
        if variant == "short" and day_index < 21:
            continue

        checkin = generate_checkin_row(patient_id, day)
        checkin["clinic_id"] = clinic
        if day == report_date:
            if variant == "action":
                checkin.update(energy_rating=2, symptoms=["fatigue"], free_text_note="Synthetic: low energy this morning.")
            elif variant == "watch":
                checkin.update(energy_rating=3, soreness_rating=3, lifestyle_tags=["late_meal"])
        checkins.append(checkin)

        if variant == "missing" and day == report_date:
            continue
        row = generate_day_metrics(profile, day, day_index, rng=rng)
        row["clinic_id"] = clinic
        if day == report_date and variant == "action":
            row["spo2_mean_pct"] = 88.0 + (index - 14) * 0.4
            row["spo2_min_pct"] = row["spo2_mean_pct"] - 2.0
        elif day == report_date and variant == "watch":
            baseline = template["base"]
            row.update(
                rhr_bpm=baseline["rhr"] + 5.0,
                hrv_rmssd_ms=max(12.0, baseline["hrv"] - 12.5),
                resp_rate_brpm=round(baseline["resp"] + 1.0, 1),
                skin_temp_delta_c=0.32,
                sleep_efficiency_pct=baseline["sleep"] - 10,
                high_exertion_prev_day=False,
            )
        summaries.append(row)
    return summaries, checkins


async def add_sandbox_patients():
    if not demo_mode():
        raise SystemExit("Run this import in a Herald Health demo database only.")

    clinic = clinic_id()
    report_date = date.fromisoformat(os.getenv("WINSLOW_DEMO_DATE") or TARGET_DATE.isoformat())
    records = {
        f"demo_extra_{index:02d}": (index, name)
        for index, name in enumerate(PATIENT_NAMES, start=1)
    }
    active_clinician = os.getenv("WINSLOW_CLINICIAN_ID", "dr_patel_01")
    patient_rows = [
        {
            "id": patient_id, "clinic_id": clinic, "full_name": name,
            "age": 23 + (index * 7) % 56, "phone_e164": f"+120255501{index:02d}",
            "assigned_clinician_id": active_clinician if index % 2 else "dr_chen_02",
            "tags": ["Synthetic sandbox"], "is_active": True,
        }
        for patient_id, (index, name) in records.items()
    ]
    async with SessionLocal.begin() as session:
        # Insert only new IDs. An existing patient's chart is left untouched.
        statement = insert(Patient).values(patient_rows).on_conflict_do_nothing(
            index_elements=[Patient.id],
        ).returning(Patient.id)
        added = set((await session.scalars(statement)).all())
        if added:
            summaries, checkins = [], []
            for patient_id in sorted(added):
                index, _ = records[patient_id]
                patient_summaries, patient_checkins = synthetic_measurements(index, patient_id, clinic, report_date)
                summaries.extend(patient_summaries)
                checkins.extend(patient_checkins)
            await session.execute(insert(DailySummary), summaries)
            await session.execute(insert(PatientDailyCheckIn), checkins)
            for days_ago in range(24, -1, -1):
                await score_clinic_day(session, clinic, report_date - timedelta(days=days_ago), patient_ids=added)

        total = await session.scalar(select(func.count()).select_from(Patient).where(
            Patient.clinic_id == clinic, Patient.is_active.is_(True),
        ))
    print(f"Added {len(added)} synthetic patients. {total} active patients in the demo clinic.")
    print(f"Open Morning Rounds on {report_date.isoformat()}.")


async def main():
    try:
        await add_sandbox_patients()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
