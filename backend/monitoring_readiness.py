"""Build the clinic's technical follow-up worklist from existing connection and chart records."""
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select

from models import DailySummary, Patient, PatientInvitation, WearableEnrollment


def readiness_status(stopped, consented, invited, connections, latest, report_day):
    if stopped:
        return "sharing_stopped"

    active = [row for row in connections if row["can_import"]]
    if active:
        if any(row["latest_day"] and report_day - timedelta(days=1) <= row["latest_day"] <= report_day
               for row in active):
            return "readings_current"
        if any(row["latest_day"] for row in active):
            return "reading_delayed"
        return "awaiting_reading"
    if any(row["status"] in {"Reconnect required", "Disconnected"} for row in connections):
        return "reconnect"
    if any(row["status"] == "Sign-in started" for row in connections):
        return "link_in_progress"
    if latest:
        return "readings_current" if report_day - latest <= timedelta(days=1) else "reading_delayed"
    if consented:
        return "choose_device"
    return "awaiting_consent" if invited else "invite_needed"


async def readiness_rows(db, clinic, patients, connections, report_day, now):
    if not patients:
        return []
    ids = [patient.id for patient in patients]
    invitations = select(PatientInvitation.token_hash).where(
        PatientInvitation.patient_id == Patient.id,
        PatientInvitation.used_at.is_(None),
        PatientInvitation.expires_at > now,
    ).exists()
    latest_summary = select(func.max(DailySummary.summary_date)).where(
        DailySummary.patient_id == Patient.id,
        DailySummary.clinic_id == clinic,
        DailySummary.summary_date <= report_day,
    ).scalar_subquery()
    inputs = await db.execute(
        select(Patient.id, WearableEnrollment.patient_id, WearableEnrollment.revoked_at,
               invitations.label("invited"), latest_summary.label("latest"))
        .outerjoin(WearableEnrollment, (WearableEnrollment.patient_id == Patient.id)
                   & (WearableEnrollment.clinic_id == clinic))
        .where(Patient.id.in_(ids), Patient.clinic_id == clinic, Patient.is_active.is_(True))
    )
    by_patient = defaultdict(list)
    for row in connections:
        by_patient[row["patient_id"]].append(row)

    names = {patient.id: patient.full_name for patient in patients}
    return [
        {
            "patient_id": patient_id,
            "patient": names[patient_id],
            "status": readiness_status(stopped, enrollment, invited, by_patient[patient_id], latest, report_day),
            "latest_chart_day": latest,
        }
        for patient_id, enrollment, stopped, invited, latest in inputs
    ]
