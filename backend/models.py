import os
from datetime import date, datetime, timezone
from typing import AsyncGenerator, Dict, List, Optional

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://winslow_app:StrongPassword@localhost:5433/winslow_v2_demo",
)

engine = create_async_engine(DATABASE_URL, pool_size=10, max_overflow=20, pool_recycle=1800)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        async with session.begin():
            yield session


class Base(DeclarativeBase):
    pass


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    age: Mapped[int] = mapped_column(Integer)
    phone_e164: Mapped[str] = mapped_column(String(24))
    assigned_clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    tags: Mapped[List[str]] = mapped_column(JSONB, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Individual home BP goal set by a clinician; empty means the clinic default (130/80 unless changed).
    bp_goal_systolic: Mapped[Optional[int]] = mapped_column(Integer)
    bp_goal_diastolic: Mapped[Optional[int]] = mapped_column(Integer)
    preferred_language: Mapped[str] = mapped_column(String(5), default="en")  # en | es: everything said to the patient
    # enrolled | comparison. Comparison patients are imported for studies only: is_active is false, so they get
    # no invites, alerts, worklist rows or agent suggestions, but their chart and trends stay viewable.
    enrollment: Mapped[str] = mapped_column(String(12), default="enrolled", server_default="enrolled")


class DailySummary(Base):
    __tablename__ = "daily_summaries"
    __table_args__ = (
        UniqueConstraint("patient_id", "summary_date", name="uq_patient_summary_date"),
        Index("ix_summaries_patient_date", "patient_id", "summary_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    summary_date: Mapped[date] = mapped_column(Date, index=True)

    provider: Mapped[str] = mapped_column(String(40))
    device_id: Mapped[Optional[str]] = mapped_column(String(80))
    fda_cleared_device: Mapped[bool] = mapped_column(Boolean, default=False)
    wear_time_hours: Mapped[float] = mapped_column(Float, default=0.0)
    last_sync_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    rhr_bpm: Mapped[Optional[float]] = mapped_column(Float)
    hrv_rmssd_ms: Mapped[Optional[float]] = mapped_column(Float)
    resp_rate_brpm: Mapped[Optional[float]] = mapped_column(Float)
    spo2_mean_pct: Mapped[Optional[float]] = mapped_column(Float)
    spo2_min_pct: Mapped[Optional[float]] = mapped_column(Float)
    skin_temp_delta_c: Mapped[Optional[float]] = mapped_column(Float)

    total_sleep_minutes: Mapped[Optional[int]] = mapped_column(Integer)
    sleep_efficiency_pct: Mapped[Optional[float]] = mapped_column(Float)
    steps: Mapped[Optional[int]] = mapped_column(Integer)
    active_strain_score: Mapped[Optional[float]] = mapped_column(Float)
    high_exertion_prev_day: Mapped[bool] = mapped_column(Boolean, default=False)


class DailyTriageScore(Base):
    __tablename__ = "daily_triage_scores"
    __table_args__ = (
        UniqueConstraint("patient_id", "summary_date", name="uq_patient_triage_date"),
        Index("ix_triage_clinic_date_score", "clinic_id", "summary_date", "priority_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    clinic_id: Mapped[str] = mapped_column(String(64))
    summary_date: Mapped[date] = mapped_column(Date)

    priority_score: Mapped[int] = mapped_column(Integer)
    tier: Mapped[str] = mapped_column(String(24))
    streak_days: Mapped[int] = mapped_column(Integer, default=0)
    headline_summary: Mapped[str] = mapped_column(String(300))
    triggered_reasons: Mapped[List[str]] = mapped_column(JSONB, default=list)
    metric_z_scores: Mapped[Dict[str, float]] = mapped_column(JSONB, default=dict)
    call_status: Mapped[str] = mapped_column(String(32), default="PENDING_OUTREACH")
    cached_ai_summaries: Mapped[Dict[str, str | Dict[str, str]]] = mapped_column(JSONB, default=dict)
    computed_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class PatientDailyCheckIn(Base):
    __tablename__ = "patient_daily_checkins"
    __table_args__ = (
        UniqueConstraint("patient_id", "log_date", name="uq_patient_checkin_date"),
        Index("ix_checkins_patient_date", "patient_id", "log_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    log_date: Mapped[date] = mapped_column(Date, index=True)

    energy_rating: Mapped[Optional[int]] = mapped_column(Integer)
    soreness_rating: Mapped[Optional[int]] = mapped_column(Integer)
    stress_rating: Mapped[Optional[int]] = mapped_column(Integer)
    lifestyle_tags: Mapped[List[str]] = mapped_column(JSONB, default=list)
    symptoms: Mapped[List[str]] = mapped_column(JSONB, default=list)
    free_text_note: Mapped[Optional[str]] = mapped_column(String(500))
    logged_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class ClinicalCallLog(Base):
    __tablename__ = "clinical_call_logs"
    __table_args__ = (
        Index("ix_calls_patient_timestamp", "patient_id", "called_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    clinician_id: Mapped[str] = mapped_column(String(64))
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    clinical_notes: Mapped[Optional[str]] = mapped_column(String(1000))
    called_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class OutreachAttempt(Base):
    __tablename__ = "outreach_attempts"
    __table_args__ = (Index("ix_attempt_patient_report_time", "patient_id", "summary_date", "attempted_at_utc"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    clinician_id: Mapped[str] = mapped_column(String(64))
    summary_date: Mapped[date] = mapped_column(Date)
    outcome: Mapped[str] = mapped_column(String(24))
    next_step: Mapped[str] = mapped_column(String(500))
    attempted_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ClinicianPreference(Base):
    __tablename__ = "clinician_preferences"

    clinician_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    preferred_summary_style: Mapped[str] = mapped_column(String(24), default="soap")
    export_columns: Mapped[List[str]] = mapped_column(
        JSONB,
        default=lambda: [
            "patient_id", "full_name", "age", "tier", "priority_score",
            "streak_days", "rhr_bpm", "hrv_rmssd_ms", "resp_rate_brpm",
            "spo2_mean_pct", "symptoms", "lifestyle_tags",
            "transmitted_days_30d", "interactive_minutes_month", "call_status",
        ],
    )
    saved_filters: Mapped[Dict[str, dict]] = mapped_column(JSONB, default=dict)

class WearableReceipt(Base):
    __tablename__ = "wearable_receipts"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    body_hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class PatientInvitation(Base):
    __tablename__ = "patient_invitations"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class PatientSession(Base):
    __tablename__ = "patient_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WearableEnrollment(Base):
    __tablename__ = "wearable_enrollments"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), unique=True)
    consent_text: Mapped[str] = mapped_column(String)
    consent_version: Mapped[str] = mapped_column(String(80))
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    target_date: Mapped[date] = mapped_column(Date)
    phase: Mapped[str] = mapped_column(String(24))
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DeliveryOutbox(Base):
    __tablename__ = "delivery_outbox"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    channel: Mapped[str] = mapped_column(String(12))
    encrypted_payload: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider_id: Mapped[Optional[str]] = mapped_column(String(255))
    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DeviceConnection(Base):
    __tablename__ = "device_connections"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    latest_day: Mapped[Optional[date]] = mapped_column(Date)
    provider_last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class SourceReading(Base):
    """One daily observation per source and physical device when an identifier is known."""
    __tablename__ = "source_readings"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    summary_date: Mapped[date] = mapped_column(Date, primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    device_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    measured: Mapped[dict] = mapped_column(JSONB)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WearableHistoryRequest(Base):
    __tablename__ = "wearable_history_requests"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    through_day: Mapped[date] = mapped_column(Date, primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    imported_days: Mapped[int] = mapped_column(Integer, default=0)


class RoundsSourcePreference(Base):
    __tablename__ = "rounds_source_preferences"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    from_day: Mapped[date] = mapped_column(Date, primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))


class MobilePairing(Base):
    __tablename__ = "mobile_pairings"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MonitoringPlanRevision(Base):
    __tablename__ = "monitoring_plan_revisions"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    owner_id: Mapped[str] = mapped_column(String(64))
    owner_name: Mapped[str] = mapped_column(String)
    cadence: Mapped[str] = mapped_column(String(16))
    metrics: Mapped[List[str]] = mapped_column(JSONB)
    effective_date: Mapped[date] = mapped_column(Date)
    author_id: Mapped[Optional[str]] = mapped_column(String(64), default=None)
    author_name: Mapped[Optional[str]] = mapped_column(String(160), default=None)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SpotObservation(Base):
    """One immutable source event, separate from daily triage inputs."""
    __tablename__ = "spot_observations"
    __table_args__ = (Index("ix_spot_patient_time", "clinic_id", "patient_id", "measured_at", "id"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    origin: Mapped[str] = mapped_column(String(20))
    observation: Mapped[dict] = mapped_column(JSONB)



class ClinicianSession(Base):
    __tablename__ = "clinician_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_name: Mapped[str] = mapped_column(String(160))
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(24), default="clinician")
    encrypted_refresh_token: Mapped[Optional[str]] = mapped_column(String)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    shift_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class MobileDeviceToken(Base):
    __tablename__ = "mobile_device_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class WebhookRetryWindow(Base):
    """Durable count of deliveries that found only aggregates or half a cuff pair for one window.

    Kept in PostgreSQL (as v2.7.3 did) so the give-up threshold survives restarts and is shared by workers."""
    __tablename__ = "webhook_retry_windows"
    window_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))



class DigestSubscription(Base):
    """How one clinician receives the 7 AM worklist: in-app, email and/or text."""
    __tablename__ = "digest_subscriptions"
    clinician_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    channels: Mapped[List[str]] = mapped_column(JSONB, default=lambda: ["web"])
    email: Mapped[Optional[str]] = mapped_column(String(254))
    phone_e164: Mapped[Optional[str]] = mapped_column(String(16))
    sms_only_when_action_required: Mapped[bool] = mapped_column(Boolean, default=True)
    # clinician, care_coordinator or on_call: decides who gets BP trend pings and urgent pages.
    role: Mapped[str] = mapped_column(String(24), default="clinician")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StaffMember(Base):
    """A person on the clinic's staff list. clinician_id is their Cognito sub (or a local id in demo mode)."""
    __tablename__ = "staff_members"
    __table_args__ = (UniqueConstraint("clinic_id", "email", name="uq_staff_clinic_email"),
                      Index("ix_staff_clinician", "clinic_id", "clinician_id"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    clinician_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254))
    phone_e164: Mapped[Optional[str]] = mapped_column(String(16))
    role: Mapped[str] = mapped_column(String(16))  # admin | clinician | coordinator
    status: Mapped[str] = mapped_column(String(12), default="invited")  # invited | active | deactivated
    invited_by: Mapped[str] = mapped_column(String(64))
    invited_by_name: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ClinicianNotification(Base):
    """In-app notification shown in the clinician web workspace."""
    __tablename__ = "clinician_notifications"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(600))
    link: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Set once browser push has been attempted for this notification (sent, or no device to send to).
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)


class WebPushSubscription(Base):
    """One browser or installed web app that a staff member allowed to show Herald notifications.
    The endpoint and keys come from the browser's PushManager; they are not secrets to the push service."""
    __tablename__ = "web_push_subscriptions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of the endpoint
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    endpoint: Mapped[str] = mapped_column(String(1024))
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[Optional[str]] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    failures: Mapped[int] = mapped_column(Integer, default=0)


class CalendarFeed(Base):
    """A clinician's Google or Outlook calendar, read through its private iCalendar (ICS) address.
    The address works like a password, so it is stored encrypted. Events are linked to patients only
    through an MRN written in the event (matched to patient_external_ids), never by name."""
    __tablename__ = "calendar_feeds"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_name: Mapped[str] = mapped_column(String(160))
    provider: Mapped[str] = mapped_column(String(16))  # google | outlook | ics
    label: Mapped[str] = mapped_column(String(80))
    encrypted_url: Mapped[str] = mapped_column(String(4000))
    url_hint: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[Dict] = mapped_column(JSONB, default=dict)


class BPAlert(Base):
    """Blood pressure follow-up alert. urgent = one very high reading (pages on-call staff);
    trend = 14-day pattern (soft ping to care coordinators, then a daily reminder while it persists)."""
    __tablename__ = "bp_alerts"
    __table_args__ = (Index("ix_bp_alert_open", "clinic_id", "status", "kind"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_notified_on: Mapped[Optional[date]] = mapped_column(Date)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[Optional[str]] = mapped_column(String(64))


class ClinicAppointment(Base):
    """A visit from the clinic's EHR or calendar (FHIR R4 Appointment, CSV export). Same table as the v3 extension."""
    __tablename__ = "clinic_appointments"
    __table_args__ = (Index("ix_appt_clinic_start", "clinic_id", "scheduled_start_utc"),)
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_name: Mapped[str] = mapped_column(String(160))
    scheduled_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=20)
    visit_type: Mapped[str] = mapped_column(String(120), default="Follow-Up Visit")
    fhir_status: Mapped[str] = mapped_column(String(24), default="booked")
    room_label: Mapped[Optional[str]] = mapped_column(String(40))
    external_source: Mapped[str] = mapped_column(String(40), default="manual")


class PatientExternalId(Base):
    """Links a Herald patient to their record in an EHR (FHIR Patient id or MRN) or other system."""
    __tablename__ = "patient_external_ids"
    clinic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    system: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[str] = mapped_column(String(128), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)


class StaffExternalId(Base):
    """Links an EHR Practitioner reference to a Herald clinician id."""
    __tablename__ = "staff_external_ids"
    clinic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    system: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[str] = mapped_column(String(128), primary_key=True)
    clinician_id: Mapped[str] = mapped_column(String(64))


class PortalMessage(Base):
    """One message in a patient's conversation with their clinic (patient portal)."""
    __tablename__ = "portal_messages"
    __table_args__ = (Index("ix_portal_thread", "clinic_id", "patient_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    author_type: Mapped[str] = mapped_column(String(12))  # patient | staff
    author_id: Mapped[str] = mapped_column(String(64))
    author_name: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(4000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    read_by_patient_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    read_by_staff_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ai_drafted: Mapped[bool] = mapped_column(Boolean, default=False)


class ClinicNote(Base):
    """Clinic documentation about a patient. Shared notes appear in the patient's portal."""
    __tablename__ = "clinic_notes"
    __table_args__ = (Index("ix_clinic_note_patient", "clinic_id", "patient_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    author_id: Mapped[str] = mapped_column(String(64))
    author_name: Mapped[str] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(8000))
    shared_with_patient: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ClinicProfile(Base):
    """One row per clinic network, created by the Herald team. Holds branding and clinic-level settings,
    never secrets. Each clinic runs its own deployment and database (its own "network")."""
    __tablename__ = "clinic_profiles"
    clinic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160))
    short_name: Mapped[str] = mapped_column(String(40))
    timezone: Mapped[str] = mapped_column(String(64))
    accent_color: Mapped[str] = mapped_column(String(7), default="#1d4ed8")
    logo_url: Mapped[Optional[str]] = mapped_column(String(500))
    support_phone_e164: Mapped[Optional[str]] = mapped_column(String(20))
    public_url: Mapped[str] = mapped_column(String(255))
    plan: Mapped[str] = mapped_column(String(40), default="study_monthly_100")
    status: Mapped[str] = mapped_column(String(16), default="active")
    bp_alert_config: Mapped[Dict] = mapped_column(JSONB, default=dict)
    enabled_providers: Mapped[List] = mapped_column(JSONB, default=list)
    enabled_assessments: Mapped[List] = mapped_column(JSONB, default=list)  # library keys; empty = all
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Append-only record of who touched protected health information, for HIPAA access reviews.
    Stores the route template and ids only, never request bodies or readings."""
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_clinic_at", "clinic_id", "at"), Index("ix_audit_patient_at", "patient_id", "at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    clinic_id: Mapped[str] = mapped_column(String(64))
    actor_type: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[Optional[str]] = mapped_column(String(64))
    actor_role: Mapped[Optional[str]] = mapped_column(String(24))
    method: Mapped[str] = mapped_column(String(8))
    route: Mapped[str] = mapped_column(String(200))
    patient_id: Mapped[Optional[str]] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    client_ip_hash: Mapped[Optional[str]] = mapped_column(String(64))
    request_id: Mapped[str] = mapped_column(String(36))


class RateLimitBucket(Base):
    """Fixed-window counters shared by every API worker (sign-in texts, assistant questions)."""
    __tablename__ = "rate_limit_buckets"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


# ---------- care management: tasks, note templates, time log, custom alert rules ----------

class CareTask(Base):
    """A follow-up the care team owes a patient (call back, recheck BP, review labs), with a due date."""
    __tablename__ = "care_tasks"
    __table_args__ = (Index("ix_care_task_open", "clinic_id", "status", "due_on"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[Optional[str]] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[Optional[str]] = mapped_column(String(2000))
    assignee_id: Mapped[str] = mapped_column(String(64), index=True)
    assignee_name: Mapped[str] = mapped_column(String(160))
    due_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | done
    source: Mapped[str] = mapped_column(String(40), default="manual")  # manual | bp_alert:<id> | rule:<id>
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[Optional[str]] = mapped_column(String(64))


class NoteTemplate(Base):
    """Reusable note text (visit follow-up, BP coaching, device setup). Team templates are shared clinic-wide."""
    __tablename__ = "note_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[Optional[str]] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(8000))
    team_shared: Mapped[bool] = mapped_column(Boolean, default=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    author_id: Mapped[str] = mapped_column(String(64))
    author_name: Mapped[str] = mapped_column(String(160))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TimeLogEntry(Base):
    """Minutes of care-team time spent on a patient (review, call, messaging). Kept for the clinic's own
    records and a future RPM billing option; v1 does not bill CPT codes."""
    __tablename__ = "time_log_entries"
    __table_args__ = (Index("ix_time_log_patient", "clinic_id", "patient_id", "logged_on"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    staff_id: Mapped[str] = mapped_column(String(64))
    staff_name: Mapped[str] = mapped_column(String(160))
    logged_on: Mapped[date] = mapped_column(Date)
    minutes: Mapped[int] = mapped_column(Integer)
    activity: Mapped[str] = mapped_column(String(24))  # data_review | call | message | visit_prep | other
    note: Mapped[Optional[str]] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AlertRule(Base):
    """A clinic-defined signal on a daily metric, checked each morning at the 06:30 prepare run.
    kind: above | below (fixed threshold) or baseline_above_pct | baseline_below_pct (vs the patient's own
    21-day average). streak_days: how many days in a row the condition must hold."""
    __tablename__ = "alert_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    metric: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(24))
    value: Mapped[float] = mapped_column(Float)
    streak_days: Mapped[int] = mapped_column(Integer, default=1)
    tag: Mapped[Optional[str]] = mapped_column(String(60))  # only patients with this tag; None = everyone
    notify_role: Mapped[str] = mapped_column(String(24), default="care_coordinator")
    create_task: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RuleAlertEvent(Base):
    """One firing of an AlertRule for one patient on one day: the patient's alert history."""
    __tablename__ = "rule_alert_events"
    __table_args__ = (Index("ix_rule_event_patient", "clinic_id", "patient_id", "on_date"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    rule_id: Mapped[str] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    on_date: Mapped[date] = mapped_column(Date)
    value: Mapped[float] = mapped_column(Float)
    detail: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | acknowledged
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------- assessments (questionnaires) ----------

class AssessmentForm(Base):
    """A clinic's own questionnaire. Validated instruments (PHQ-9, GAD-7, ...) live in code, in assessments.LIBRARY."""
    __tablename__ = "assessment_forms"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[Optional[str]] = mapped_column(String(500))
    questions: Mapped[List] = mapped_column(JSONB)
    scored: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AssessmentAssignment(Base):
    """One questionnaire sent to one patient. repeat_every_days re-sends it after each completion."""
    __tablename__ = "assessment_assignments"
    __table_args__ = (Index("ix_assess_patient", "clinic_id", "patient_id", "status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    form_key: Mapped[str] = mapped_column(String(64))  # library key or "custom:<form id>"
    form_name: Mapped[str] = mapped_column(String(120))
    due_on: Mapped[date] = mapped_column(Date)
    repeat_every_days: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="assigned")  # assigned | completed | cancelled
    assigned_by: Mapped[str] = mapped_column(String(64))
    assigned_by_name: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Filled on completion
    answers: Mapped[Dict] = mapped_column(JSONB, default=dict)
    score: Mapped[Optional[float]] = mapped_column(Float)
    band: Mapped[Optional[str]] = mapped_column(String(60))
    flags: Mapped[List] = mapped_column(JSONB, default=list)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(64))
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # portal (answered by the patient) | recorded (staff entered a past result) | imported (spreadsheet)
    source: Mapped[str] = mapped_column(String(20), default="portal")
    source_note: Mapped[Optional[str]] = mapped_column(String(300))  # e.g. "Paper form at 2026-10 visit"
    document_id: Mapped[Optional[str]] = mapped_column(String(64))   # scanned form, in patient_documents


class PatientDocument(Base):
    """A file filed in the patient's record (scanned questionnaire, outside report). Stored encrypted."""
    __tablename__ = "patient_documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # assessment
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(80))
    encrypted_content: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------- labs ----------

class LabDocument(Base):
    """An uploaded lab report (PDF). The file is stored encrypted; extracted values wait as drafts until staff confirm them."""
    __tablename__ = "lab_documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(200))
    encrypted_content: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="needs_review")  # needs_review | reviewed
    extracted: Mapped[int] = mapped_column(Integer, default=0)
    lab_name: Mapped[Optional[str]] = mapped_column(String(60))  # Quest Diagnostics, Labcorp, ... when detected
    uploaded_by: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LabResult(Base):
    """One lab value. source: ehr (FHIR Observation), pdf (extracted, confirmed by staff) or manual."""
    __tablename__ = "lab_results"
    __table_args__ = (Index("ix_lab_patient_code", "clinic_id", "patient_id", "code", "collected_at"),
                      UniqueConstraint("clinic_id", "source_ref", name="uq_lab_source_ref"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(40))  # LOINC where known
    name: Mapped[str] = mapped_column(String(120))
    value: Mapped[Optional[float]] = mapped_column(Float)
    value_text: Mapped[Optional[str]] = mapped_column(String(120))
    unit: Mapped[Optional[str]] = mapped_column(String(40))
    ref_low: Mapped[Optional[float]] = mapped_column(Float)
    ref_high: Mapped[Optional[float]] = mapped_column(Float)
    ref_text: Mapped[Optional[str]] = mapped_column(String(80))
    flag: Mapped[Optional[str]] = mapped_column(String(8))  # L | H | N | A
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(12))
    source_ref: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(8), default="final")  # final | draft
    document_id: Mapped[Optional[str]] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(64))


# ---------- Dexcom continuous glucose ----------

class DexcomConnection(Base):
    """A patient's Dexcom account, authorized by the patient through Dexcom's OAuth. Tokens are encrypted."""
    __tablename__ = "dexcom_connections"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    encrypted_tokens: Mapped[str] = mapped_column(String(4000))
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | needs_reconnect | revoked
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    synced_through: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[Optional[str]] = mapped_column(String(200))


class GlucoseDaily(Base):
    """One local day of CGM readings, summarized with the international consensus metrics."""
    __tablename__ = "glucose_daily"
    __table_args__ = (UniqueConstraint("patient_id", "day", name="uq_glucose_patient_day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    readings: Mapped[int] = mapped_column(Integer)
    mean_mg_dl: Mapped[float] = mapped_column(Float)
    sd_mg_dl: Mapped[float] = mapped_column(Float)
    time_in_range_pct: Mapped[float] = mapped_column(Float)     # 70-180 mg/dL
    time_below_pct: Mapped[float] = mapped_column(Float)        # <70
    time_very_low_pct: Mapped[float] = mapped_column(Float)     # <54
    time_above_pct: Mapped[float] = mapped_column(Float)        # >180
    min_mg_dl: Mapped[float] = mapped_column(Float)
    max_mg_dl: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20), default="dexcom")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------- clinician agent ----------

class ClinicProtocol(Base):
    """A clinic's own BP treatment protocol, uploaded by an admin. One version is active at a time; older
    versions are kept so every agent suggestion can show which version it applied."""
    __tablename__ = "clinic_protocols"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(160))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | active | retired
    rules: Mapped[Dict] = mapped_column(JSONB, default=dict)  # target, min_valid_days, recheck_days, steps
    document_id: Mapped[Optional[str]] = mapped_column(String(36))  # the clinic's own written protocol (patient_documents)
    created_by: Mapped[str] = mapped_column(String(64))
    created_by_name: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[Optional[str]] = mapped_column(String(64))
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class TreatmentEvent(Base):
    """A documented treatment decision: a medication started or changed, or a reason not to change."""
    __tablename__ = "treatment_events"
    __table_args__ = (Index("ix_treatment_patient_on", "clinic_id", "patient_id", "on_date"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    on_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20))  # med_start | med_change | med_stop | no_change_reason | med_list
    detail: Mapped[str] = mapped_column(String(1000))
    source: Mapped[str] = mapped_column(String(20), default="staff")  # staff | agent | ehr | import
    recorded_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentSuggestion(Base):
    """One run of the clinician agent for one patient: what changed, why, the protocol step, the citations
    and a draft. Nothing reaches the patient or the record until an admin approves it."""
    __tablename__ = "agent_suggestions"
    __table_args__ = (Index("ix_agent_clinic_status", "clinic_id", "status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trigger: Mapped[str] = mapped_column(String(20))  # morning | staff
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | approved | dismissed | superseded
    situation: Mapped[str] = mapped_column(String(30))  # protocol condition id, or thin_data / no_protocol / at_target
    what_changed: Mapped[str] = mapped_column(String(600))
    why: Mapped[List] = mapped_column(JSONB, default=list)       # [{text, citation}]
    next_step: Mapped[Dict] = mapped_column(JSONB, default=dict)  # {text, step_id, options, protocol_id, protocol_version}
    citations: Mapped[List] = mapped_column(JSONB, default=list)  # [{id, kind, label, detail, strength}]
    draft_kind: Mapped[str] = mapped_column(String(20))           # patient_message | clinic_note | visit_agenda
    draft_text: Mapped[str] = mapped_column(String(4000))
    language: Mapped[str] = mapped_column(String(5), default="en")
    generator: Mapped[str] = mapped_column(String(20), default="rules")  # rules | bedrock
    grounding: Mapped[Dict] = mapped_column(JSONB, default=dict)
    final_text: Mapped[Optional[str]] = mapped_column(String(4000))
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_by: Mapped[Optional[str]] = mapped_column(String(64))
    decided_by_name: Mapped[Optional[str]] = mapped_column(String(160))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    dismiss_reason: Mapped[Optional[str]] = mapped_column(String(300))


class LabFeed(Base):
    """A direct results interface from a reference lab (Quest, Labcorp, or another lab) for this clinic's
    account. Messages arrive as HL7 v2 ORU^R01, posted by the clinic's interface engine or dropped in S3."""
    __tablename__ = "lab_feeds"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    lab: Mapped[str] = mapped_column(String(20))  # quest | labcorp | other
    label: Mapped[str] = mapped_column(String(120))
    account_number: Mapped[Optional[str]] = mapped_column(String(40))  # the clinic's client account at the lab
    transport: Mapped[str] = mapped_column(String(12), default="https")  # https | s3
    s3_prefix: Mapped[Optional[str]] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | paused
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[Optional[str]] = mapped_column(String(300))


class LabFeedMessage(Base):
    """One HL7 message from a lab feed. Unmatched messages wait for staff to pick the patient (never by name)."""
    __tablename__ = "lab_feed_messages"
    __table_args__ = (UniqueConstraint("feed_id", "control_id", name="uq_lab_feed_control"),
                      Index("ix_lab_feed_msg_status", "clinic_id", "status", "received_at"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64))
    feed_id: Mapped[str] = mapped_column(ForeignKey("lab_feeds.id", ondelete="CASCADE"))
    control_id: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12))  # filed | unmatched | error
    patient_id: Mapped[Optional[str]] = mapped_column(String(64))
    summary: Mapped[Dict] = mapped_column(JSONB, default=dict)  # lab, collected date, tests, abnormal count; ids for matching
    content: Mapped[str] = mapped_column(Text)  # the HL7 message, Fernet-encrypted
    error: Mapped[Optional[str]] = mapped_column(String(300))
    matched_by: Mapped[Optional[str]] = mapped_column(String(64))


# ---------- Herald Commons: the cross-clinic forum (hub tables; only the hub deployment writes these) ----------

class ForumPost(Base):
    """A post shared between clinics. No patient details: text is screened, and shared studies only carry
    aggregate numbers with small groups suppressed."""
    __tablename__ = "forum_posts"
    __table_args__ = (Index("ix_forum_post_feed", "community", "status", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    community: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(12))  # discussion | protocol | study
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    attachment: Mapped[Optional[Dict]] = mapped_column(JSONB)
    clinic_id: Mapped[str] = mapped_column(String(64))
    clinic_name: Mapped[str] = mapped_column(String(160))
    author_id: Mapped[str] = mapped_column(String(64))
    author_name: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    score: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    reports: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12), default="visible")  # visible | held | removed


class ForumComment(Base):
    __tablename__ = "forum_comments"
    __table_args__ = (Index("ix_forum_comment_post", "post_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    post_id: Mapped[str] = mapped_column(ForeignKey("forum_posts.id", ondelete="CASCADE"))
    parent_id: Mapped[Optional[str]] = mapped_column(String(36))
    body: Mapped[str] = mapped_column(String(5000))
    clinic_id: Mapped[str] = mapped_column(String(64))
    clinic_name: Mapped[str] = mapped_column(String(160))
    author_id: Mapped[str] = mapped_column(String(64))
    author_name: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    score: Mapped[int] = mapped_column(Integer, default=0)
    reports: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12), default="visible")


class ForumVote(Base):
    __tablename__ = "forum_votes"
    target_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    voter: Mapped[str] = mapped_column(String(140), primary_key=True)  # clinic_id:author_id
    value: Mapped[int] = mapped_column(Integer)  # 1 | -1
    reported: Mapped[bool] = mapped_column(Boolean, default=False)
