"""Idempotent v2.7.4 schema upgrade: plan coverage authors, Cognito refresh vault, and mobile tokens."""
import asyncio
from sqlalchemy import text
from models import ClinicianSession, MobileDeviceToken, SpotObservation, WebhookRetryWindow, DigestSubscription, ClinicianNotification, BPAlert, ClinicAppointment, PatientExternalId, StaffExternalId, PortalMessage, ClinicNote, ClinicProfile, AuditEvent, RateLimitBucket, WebPushSubscription, CalendarFeed, CareTask, NoteTemplate, TimeLogEntry, AlertRule, RuleAlertEvent, AssessmentForm, AssessmentAssignment, LabDocument, LabResult, DexcomConnection, GlucoseDaily, PatientDocument, StaffMember, ClinicProtocol, TreatmentEvent, AgentSuggestion, LabFeed, LabFeedMessage, ForumPost, ForumComment, ForumVote, Base, engine


async def upgrade():
    async with engine.begin() as conn:
        # A fresh database gets every table; an older one gets the missing tables and columns below.
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(SpotObservation.__table__.create, checkfirst=True)
        await conn.run_sync(ClinicianSession.__table__.create, checkfirst=True)
        await conn.run_sync(MobileDeviceToken.__table__.create, checkfirst=True)
        await conn.run_sync(WebhookRetryWindow.__table__.create, checkfirst=True)
        await conn.run_sync(DigestSubscription.__table__.create, checkfirst=True)
        await conn.run_sync(ClinicianNotification.__table__.create, checkfirst=True)
        await conn.run_sync(BPAlert.__table__.create, checkfirst=True)
        for table in (ClinicAppointment, PatientExternalId, StaffExternalId, PortalMessage, ClinicNote,
                      ClinicProfile, AuditEvent, RateLimitBucket, WebPushSubscription, CalendarFeed, CareTask, NoteTemplate,
                      TimeLogEntry, AlertRule, RuleAlertEvent, AssessmentForm, AssessmentAssignment, LabDocument, LabResult, DexcomConnection, GlucoseDaily, PatientDocument, StaffMember, ClinicProtocol, TreatmentEvent, AgentSuggestion, LabFeed, LabFeedMessage, ForumPost, ForumComment, ForumVote):
            await conn.run_sync(table.__table__.create, checkfirst=True)
        await conn.execute(text(
            "ALTER TABLE digest_subscriptions ADD COLUMN IF NOT EXISTS role VARCHAR(24) NOT NULL DEFAULT 'clinician';"
        ))
        await conn.execute(text(
            "ALTER TABLE monitoring_plan_revisions ADD COLUMN IF NOT EXISTS author_id VARCHAR(64);"
        ))
        await conn.execute(text(
            "ALTER TABLE clinician_notifications ADD COLUMN IF NOT EXISTS pushed_at TIMESTAMPTZ;"
        ))
        await conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_clinician_notifications_pushed_at ON clinician_notifications (pushed_at);"
        ))
        await conn.execute(text(
            "ALTER TABLE monitoring_plan_revisions ADD COLUMN IF NOT EXISTS author_name VARCHAR(160);"
        ))
        for statement in ("ALTER TABLE patients ADD COLUMN IF NOT EXISTS bp_goal_systolic INTEGER;",
                          "ALTER TABLE patients ADD COLUMN IF NOT EXISTS enrollment VARCHAR(12) NOT NULL DEFAULT 'enrolled';",
                          "ALTER TABLE patients ADD COLUMN IF NOT EXISTS bp_goal_diastolic INTEGER;",
                          "ALTER TABLE clinic_profiles ADD COLUMN IF NOT EXISTS enabled_assessments JSONB NOT NULL DEFAULT '[]'::jsonb;",
                          "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'portal';",
                          "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS source_note VARCHAR(300);",
                          "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS document_id VARCHAR(64);",
                          "ALTER TABLE lab_documents ADD COLUMN IF NOT EXISTS lab_name VARCHAR(60);",
                          "ALTER TABLE patients ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(5) NOT NULL DEFAULT 'en';"):
            await conn.execute(text(statement))
    await engine.dispose()
    print("Herald Health v2.7.4 schema upgrade complete.")


if __name__ == "__main__":
    asyncio.run(upgrade())
