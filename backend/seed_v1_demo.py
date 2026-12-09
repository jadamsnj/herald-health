"""Add synthetic v1 demo content to an existing seeded demo database: home blood pressure readings,
BP alerts, today's schedule with external-id links, staff roles, a patient conversation and notes.

Fictional data only. Refuses to run unless WINSLOW_AUTH_MODE=demo. Safe to re-run."""
import asyncio
import os
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from bp_alerts import evaluate_trends
from models import (Base, ClinicAppointment, ClinicNote, DigestSubscription, Patient, PatientExternalId,
                    PortalMessage, SessionLocal, engine)
from spot_observations import Observation, Source, record
from workspace_auth import clinic_id


async def main():
    if os.getenv("WINSLOW_AUTH_MODE") != "demo":
        raise SystemExit("Run only against the synthetic demo (WINSLOW_AUTH_MODE=demo).")
    zone = ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))
    today = datetime.now(zone).date()
    clinic = clinic_id()
    clinician = os.getenv("WINSLOW_CLINICIAN_ID", "dr_patel_01")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal.begin() as db:
        patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, Patient.is_active.is_(True))
                                     .order_by(Patient.id).limit(6))).all()
        if len(patients) < 4:
            raise SystemExit("Seed the demo patients first (seed_winslow_data.py).")
        rising, steady_high, normal, urgent = patients[:4]
        plans = {rising.id: lambda i: (122 + i * 1.6, 78 + i * 0.5), steady_high.id: lambda i: (138 + (i % 3), 88),
                 normal.id: lambda i: (116 + (i % 4), 74)}
        for patient in (rising, steady_high, normal):
            for i in range(14):
                day = today - timedelta(days=13 - i)
                sys_, dia = plans[patient.id](i)
                await record(db, patient, "companion", Observation(
                    event_id=f"demo-bp-{day}", kind="blood_pressure", unit="mmHg", source=Source(provider="apple", device_model="Omron cuff"),
                    measured_at=datetime.combine(day, time(7, 30), zone), systolic=round(sys_), diastolic=round(dia)))
        await record(db, urgent, "companion", Observation(
            event_id=f"demo-bp-urgent-{today}", kind="blood_pressure", unit="mmHg", source=Source(provider="ble_cuff"),
            measured_at=datetime.combine(today, time(6, 45), zone), systolic=184, diastolic=104))
        await record(db, normal, "companion", Observation(
            event_id=f"demo-weight-{today}", kind="weight", unit="lb", source=Source(provider="withings"),
            measured_at=datetime.combine(today, time(7, 0), zone), weight=181.4))

        now = datetime.now(timezone.utc)
        for cid, role in ((clinician, "care_coordinator"),):
            stmt = insert(DigestSubscription).values(clinician_id=cid, clinic_id=clinic, channels=["web"], role=role, updated_at=now)
            await db.execute(stmt.on_conflict_do_update(index_elements=["clinician_id"], set_={"role": role}))
        await evaluate_trends(db, clinic, today)

        for n, patient in enumerate(patients[:5]):
            mrn = f"DEMO-{n + 1:03d}"
            await db.execute(insert(PatientExternalId).values(clinic_id=clinic, system="mrn", value=mrn, patient_id=patient.id)
                             .on_conflict_do_nothing())
            start = datetime.combine(today, time(9 + n), zone)
            values = dict(id=f"demo:{today}:{n}", clinic_id=clinic, patient_id=patient.id, clinician_id=clinician,
                          clinician_name=os.getenv("WINSLOW_CLINICIAN_NAME", "Dr. Patel"), scheduled_start_utc=start.astimezone(timezone.utc),
                          duration_minutes=20 if n % 2 else 30, visit_type="Hypertension follow-up" if n < 3 else "Annual preventive visit",
                          fhir_status="booked", room_label=f"Exam {n + 1}", external_source="demo")
            await db.execute(insert(ClinicAppointment).values(**values).on_conflict_do_nothing())

        if not await db.scalar(select(PortalMessage.id).where(PortalMessage.patient_id == rising.id)):
            base = now - timedelta(hours=3)
            db.add(PortalMessage(id=str(uuid.uuid4()), clinic_id=clinic, patient_id=rising.id, author_type="patient",
                                 author_id=rising.id, author_name=rising.full_name, created_at=base, read_by_patient_at=base,
                                 body="My morning readings keep creeping up this week. Should I be worried?"))
            db.add(ClinicNote(id=str(uuid.uuid4()), clinic_id=clinic, patient_id=rising.id, author_id=clinician,
                              author_name=os.getenv("WINSLOW_CLINICIAN_NAME", "Dr. Patel"), title="Home BP routine",
                              body="Take two readings each morning before coffee, seated, arm supported. Log any symptoms.",
                              shared_with_patient=True, created_at=base - timedelta(days=2)))
    await engine.dispose()
    print(f"Demo v1 content ready for {today}: BP readings, alerts, {min(5, len(patients))} visits, one conversation.")


if __name__ == "__main__":
    asyncio.run(main())
