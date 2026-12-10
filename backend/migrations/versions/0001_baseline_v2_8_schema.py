"""Baseline: the whole Herald schema as of v2.8 (frozen; later changes go in new revisions).

A fresh database gets every table. A database made before Alembic (by upgrade_v274.py or
provision_clinic.py) is adopted: missing tables are created, the columns upgrade_v274.py used to add
are added if absent, and nothing that exists is changed or dropped.

Revision ID: 0001
Revises: 
Created: 2026-12-09 18:45:19.522876
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None



# Columns that upgrade_v274.py added to older databases. Kept verbatim so adoption matches it exactly.
LEGACY_COLUMNS = (
    "ALTER TABLE digest_subscriptions ADD COLUMN IF NOT EXISTS role VARCHAR(24) NOT NULL DEFAULT 'clinician'",
    "ALTER TABLE monitoring_plan_revisions ADD COLUMN IF NOT EXISTS author_id VARCHAR(64)",
    "ALTER TABLE monitoring_plan_revisions ADD COLUMN IF NOT EXISTS author_name VARCHAR(160)",
    "ALTER TABLE clinician_notifications ADD COLUMN IF NOT EXISTS pushed_at TIMESTAMPTZ",
    "CREATE INDEX IF NOT EXISTS ix_clinician_notifications_pushed_at ON clinician_notifications (pushed_at)",
    "ALTER TABLE patients ADD COLUMN IF NOT EXISTS bp_goal_systolic INTEGER",
    "ALTER TABLE patients ADD COLUMN IF NOT EXISTS bp_goal_diastolic INTEGER",
    "ALTER TABLE patients ADD COLUMN IF NOT EXISTS enrollment VARCHAR(12) NOT NULL DEFAULT 'enrolled'",
    "ALTER TABLE patients ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(5) NOT NULL DEFAULT 'en'",
    "ALTER TABLE clinic_profiles ADD COLUMN IF NOT EXISTS enabled_assessments JSONB NOT NULL DEFAULT '[]'::jsonb",
    "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'portal'",
    "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS source_note VARCHAR(300)",
    "ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS document_id VARCHAR(64)",
    "ALTER TABLE lab_documents ADD COLUMN IF NOT EXISTS lab_name VARCHAR(60)",
)

_existing: set = set()


def _table(name, *columns, **kw):
    if name not in _existing:
        op.create_table(name, *columns, **kw)


def _index(name, table, columns, **kw):
    if table not in _existing:  # a table that existed already keeps its own indexes
        op.create_index(name, table, columns, **kw)


def upgrade() -> None:
    _existing.clear()
    _existing.update(inspect(op.get_bind()).get_table_names())
    _create_tables()
    if _existing:
        for statement in LEGACY_COLUMNS:
            op.execute(statement)


def _create_tables() -> None:
    _table('alert_rules',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('metric', sa.String(length=32), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('value', sa.Float(), nullable=False),
    sa.Column('streak_days', sa.Integer(), nullable=False),
    sa.Column('tag', sa.String(length=60), nullable=True),
    sa.Column('notify_role', sa.String(length=24), nullable=False),
    sa.Column('create_task', sa.Boolean(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_alert_rules_clinic_id'), 'alert_rules', ['clinic_id'], unique=False)
    _table('assessment_forms',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('questions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('scored', sa.Boolean(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_assessment_forms_clinic_id'), 'assessment_forms', ['clinic_id'], unique=False)
    _table('audit_events',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('actor_type', sa.String(length=16), nullable=False),
    sa.Column('actor_id', sa.String(length=64), nullable=True),
    sa.Column('actor_role', sa.String(length=24), nullable=True),
    sa.Column('method', sa.String(length=8), nullable=False),
    sa.Column('route', sa.String(length=200), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=True),
    sa.Column('status_code', sa.Integer(), nullable=False),
    sa.Column('client_ip_hash', sa.String(length=64), nullable=True),
    sa.Column('request_id', sa.String(length=36), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_audit_clinic_at', 'audit_events', ['clinic_id', 'at'], unique=False)
    _index('ix_audit_patient_at', 'audit_events', ['patient_id', 'at'], unique=False)
    _table('calendar_feeds',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_name', sa.String(length=160), nullable=False),
    sa.Column('provider', sa.String(length=16), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('encrypted_url', sa.String(length=4000), nullable=False),
    sa.Column('url_hint', sa.String(length=80), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_calendar_feeds_clinic_id'), 'calendar_feeds', ['clinic_id'], unique=False)
    _index(op.f('ix_calendar_feeds_clinician_id'), 'calendar_feeds', ['clinician_id'], unique=False)
    _table('clinic_profiles',
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('display_name', sa.String(length=160), nullable=False),
    sa.Column('short_name', sa.String(length=40), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('accent_color', sa.String(length=7), nullable=False),
    sa.Column('logo_url', sa.String(length=500), nullable=True),
    sa.Column('support_phone_e164', sa.String(length=20), nullable=True),
    sa.Column('public_url', sa.String(length=255), nullable=False),
    sa.Column('plan', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('bp_alert_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('enabled_providers', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('enabled_assessments', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('clinic_id')
    )
    _table('clinic_protocols',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('rules', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('document_id', sa.String(length=36), nullable=True),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('created_by_name', sa.String(length=160), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('activated_by', sa.String(length=64), nullable=True),
    sa.Column('activated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_clinic_protocols_clinic_id'), 'clinic_protocols', ['clinic_id'], unique=False)
    _table('clinician_notifications',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('title', sa.String(length=160), nullable=False),
    sa.Column('body', sa.String(length=600), nullable=False),
    sa.Column('link', sa.String(length=300), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('pushed_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_clinician_notifications_clinic_id'), 'clinician_notifications', ['clinic_id'], unique=False)
    _index(op.f('ix_clinician_notifications_clinician_id'), 'clinician_notifications', ['clinician_id'], unique=False)
    _index(op.f('ix_clinician_notifications_pushed_at'), 'clinician_notifications', ['pushed_at'], unique=False)
    _table('clinician_preferences',
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('preferred_summary_style', sa.String(length=24), nullable=False),
    sa.Column('export_columns', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('saved_filters', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.PrimaryKeyConstraint('clinician_id')
    )
    _index(op.f('ix_clinician_preferences_clinic_id'), 'clinician_preferences', ['clinic_id'], unique=False)
    _table('clinician_sessions',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_name', sa.String(length=160), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('role', sa.String(length=24), nullable=False),
    sa.Column('encrypted_refresh_token', sa.String(), nullable=True),
    sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('shift_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('token_hash')
    )
    _index(op.f('ix_clinician_sessions_clinic_id'), 'clinician_sessions', ['clinic_id'], unique=False)
    _index(op.f('ix_clinician_sessions_clinician_id'), 'clinician_sessions', ['clinician_id'], unique=False)
    _table('delivery_outbox',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('channel', sa.String(length=12), nullable=False),
    sa.Column('encrypted_payload', sa.String(), nullable=False),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('provider_id', sa.String(length=255), nullable=True),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_delivery_outbox_status'), 'delivery_outbox', ['status'], unique=False)
    _table('digest_subscriptions',
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('channels', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('phone_e164', sa.String(length=16), nullable=True),
    sa.Column('sms_only_when_action_required', sa.Boolean(), nullable=False),
    sa.Column('role', sa.String(length=24), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('clinician_id')
    )
    _index(op.f('ix_digest_subscriptions_clinic_id'), 'digest_subscriptions', ['clinic_id'], unique=False)
    _table('forum_posts',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('community', sa.String(length=32), nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('attachment', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_name', sa.String(length=160), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('author_name', sa.String(length=160), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('score', sa.Integer(), nullable=False),
    sa.Column('comment_count', sa.Integer(), nullable=False),
    sa.Column('reports', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_forum_post_feed', 'forum_posts', ['community', 'status', 'created_at'], unique=False)
    _table('forum_votes',
    sa.Column('target_id', sa.String(length=36), nullable=False),
    sa.Column('voter', sa.String(length=140), nullable=False),
    sa.Column('value', sa.Integer(), nullable=False),
    sa.Column('reported', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('target_id', 'voter')
    )
    _table('lab_feeds',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('lab', sa.String(length=20), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=False),
    sa.Column('account_number', sa.String(length=40), nullable=True),
    sa.Column('transport', sa.String(length=12), nullable=False),
    sa.Column('s3_prefix', sa.String(length=200), nullable=True),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_received_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=300), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_lab_feeds_clinic_id'), 'lab_feeds', ['clinic_id'], unique=False)
    _table('note_templates',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('category', sa.String(length=60), nullable=True),
    sa.Column('title', sa.String(length=160), nullable=False),
    sa.Column('body', sa.String(length=8000), nullable=False),
    sa.Column('team_shared', sa.Boolean(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('author_name', sa.String(length=160), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_note_templates_clinic_id'), 'note_templates', ['clinic_id'], unique=False)
    _table('patients',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('full_name', sa.String(length=160), nullable=False),
    sa.Column('age', sa.Integer(), nullable=False),
    sa.Column('phone_e164', sa.String(length=24), nullable=False),
    sa.Column('assigned_clinician_id', sa.String(length=64), nullable=False),
    sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('bp_goal_systolic', sa.Integer(), nullable=True),
    sa.Column('bp_goal_diastolic', sa.Integer(), nullable=True),
    sa.Column('preferred_language', sa.String(length=5), nullable=False),
    sa.Column('enrollment', sa.String(length=12), server_default='enrolled', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_patients_assigned_clinician_id'), 'patients', ['assigned_clinician_id'], unique=False)
    _index(op.f('ix_patients_clinic_id'), 'patients', ['clinic_id'], unique=False)
    _table('pipeline_runs',
    sa.Column('id', sa.String(length=160), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('target_date', sa.Date(), nullable=False),
    sa.Column('phase', sa.String(length=24), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_pipeline_runs_clinic_id'), 'pipeline_runs', ['clinic_id'], unique=False)
    _table('rate_limit_buckets',
    sa.Column('key', sa.String(length=128), nullable=False),
    sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('key', 'window_start')
    )
    _table('staff_external_ids',
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('system', sa.String(length=200), nullable=False),
    sa.Column('value', sa.String(length=128), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('clinic_id', 'system', 'value')
    )
    _table('staff_members',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('phone_e164', sa.String(length=16), nullable=True),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('invited_by', sa.String(length=64), nullable=False),
    sa.Column('invited_by_name', sa.String(length=160), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('clinic_id', 'email', name='uq_staff_clinic_email')
    )
    _index('ix_staff_clinician', 'staff_members', ['clinic_id', 'clinician_id'], unique=False)
    _table('wearable_receipts',
    sa.Column('id', sa.String(length=255), nullable=False),
    sa.Column('body_hash', sa.String(length=64), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _table('web_push_subscriptions',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('endpoint', sa.String(length=1024), nullable=False),
    sa.Column('p256dh', sa.String(length=200), nullable=False),
    sa.Column('auth', sa.String(length=64), nullable=False),
    sa.Column('user_agent', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_success_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('failures', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_web_push_subscriptions_clinic_id'), 'web_push_subscriptions', ['clinic_id'], unique=False)
    _index(op.f('ix_web_push_subscriptions_clinician_id'), 'web_push_subscriptions', ['clinician_id'], unique=False)
    _table('webhook_retry_windows',
    sa.Column('window_key', sa.String(length=64), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('window_key')
    )
    _table('agent_suggestions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('situation', sa.String(length=30), nullable=False),
    sa.Column('what_changed', sa.String(length=600), nullable=False),
    sa.Column('why', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('next_step', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('citations', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('draft_kind', sa.String(length=20), nullable=False),
    sa.Column('draft_text', sa.String(length=4000), nullable=False),
    sa.Column('language', sa.String(length=5), nullable=False),
    sa.Column('generator', sa.String(length=20), nullable=False),
    sa.Column('grounding', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('final_text', sa.String(length=4000), nullable=True),
    sa.Column('edited', sa.Boolean(), nullable=False),
    sa.Column('decided_by', sa.String(length=64), nullable=True),
    sa.Column('decided_by_name', sa.String(length=160), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('dismiss_reason', sa.String(length=300), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_agent_clinic_status', 'agent_suggestions', ['clinic_id', 'status'], unique=False)
    _index(op.f('ix_agent_suggestions_patient_id'), 'agent_suggestions', ['patient_id'], unique=False)
    _table('assessment_assignments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('form_key', sa.String(length=64), nullable=False),
    sa.Column('form_name', sa.String(length=120), nullable=False),
    sa.Column('due_on', sa.Date(), nullable=False),
    sa.Column('repeat_every_days', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('assigned_by', sa.String(length=64), nullable=False),
    sa.Column('assigned_by_name', sa.String(length=160), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('answers', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('score', sa.Float(), nullable=True),
    sa.Column('band', sa.String(length=60), nullable=True),
    sa.Column('flags', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('reviewed_by', sa.String(length=64), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('source_note', sa.String(length=300), nullable=True),
    sa.Column('document_id', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_assess_patient', 'assessment_assignments', ['clinic_id', 'patient_id', 'status'], unique=False)
    _table('bp_alerts',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_notified_on', sa.Date(), nullable=True),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolved_by', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_bp_alert_open', 'bp_alerts', ['clinic_id', 'status', 'kind'], unique=False)
    _index(op.f('ix_bp_alerts_patient_id'), 'bp_alerts', ['patient_id'], unique=False)
    _table('care_tasks',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=True),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('detail', sa.String(length=2000), nullable=True),
    sa.Column('assignee_id', sa.String(length=64), nullable=False),
    sa.Column('assignee_name', sa.String(length=160), nullable=False),
    sa.Column('due_on', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('source', sa.String(length=40), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_by', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_care_task_open', 'care_tasks', ['clinic_id', 'status', 'due_on'], unique=False)
    _index(op.f('ix_care_tasks_assignee_id'), 'care_tasks', ['assignee_id'], unique=False)
    _index(op.f('ix_care_tasks_patient_id'), 'care_tasks', ['patient_id'], unique=False)
    _table('clinic_appointments',
    sa.Column('id', sa.String(length=96), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_name', sa.String(length=160), nullable=False),
    sa.Column('scheduled_start_utc', sa.DateTime(timezone=True), nullable=False),
    sa.Column('duration_minutes', sa.Integer(), nullable=False),
    sa.Column('visit_type', sa.String(length=120), nullable=False),
    sa.Column('fhir_status', sa.String(length=24), nullable=False),
    sa.Column('room_label', sa.String(length=40), nullable=True),
    sa.Column('external_source', sa.String(length=40), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_appt_clinic_start', 'clinic_appointments', ['clinic_id', 'scheduled_start_utc'], unique=False)
    _index(op.f('ix_clinic_appointments_clinic_id'), 'clinic_appointments', ['clinic_id'], unique=False)
    _index(op.f('ix_clinic_appointments_clinician_id'), 'clinic_appointments', ['clinician_id'], unique=False)
    _index(op.f('ix_clinic_appointments_patient_id'), 'clinic_appointments', ['patient_id'], unique=False)
    _table('clinic_notes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('author_name', sa.String(length=160), nullable=False),
    sa.Column('title', sa.String(length=160), nullable=False),
    sa.Column('body', sa.String(length=8000), nullable=False),
    sa.Column('shared_with_patient', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_clinic_note_patient', 'clinic_notes', ['clinic_id', 'patient_id', 'created_at'], unique=False)
    _table('clinical_call_logs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('duration_seconds', sa.Integer(), nullable=False),
    sa.Column('clinical_notes', sa.String(length=1000), nullable=True),
    sa.Column('called_at_utc', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_calls_patient_timestamp', 'clinical_call_logs', ['patient_id', 'called_at_utc'], unique=False)
    _table('daily_summaries',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('summary_date', sa.Date(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('device_id', sa.String(length=80), nullable=True),
    sa.Column('fda_cleared_device', sa.Boolean(), nullable=False),
    sa.Column('wear_time_hours', sa.Float(), nullable=False),
    sa.Column('last_sync_utc', sa.DateTime(timezone=True), nullable=False),
    sa.Column('rhr_bpm', sa.Float(), nullable=True),
    sa.Column('hrv_rmssd_ms', sa.Float(), nullable=True),
    sa.Column('resp_rate_brpm', sa.Float(), nullable=True),
    sa.Column('spo2_mean_pct', sa.Float(), nullable=True),
    sa.Column('spo2_min_pct', sa.Float(), nullable=True),
    sa.Column('skin_temp_delta_c', sa.Float(), nullable=True),
    sa.Column('total_sleep_minutes', sa.Integer(), nullable=True),
    sa.Column('sleep_efficiency_pct', sa.Float(), nullable=True),
    sa.Column('steps', sa.Integer(), nullable=True),
    sa.Column('active_strain_score', sa.Float(), nullable=True),
    sa.Column('high_exertion_prev_day', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('patient_id', 'summary_date', name='uq_patient_summary_date')
    )
    _index(op.f('ix_daily_summaries_clinic_id'), 'daily_summaries', ['clinic_id'], unique=False)
    _index(op.f('ix_daily_summaries_summary_date'), 'daily_summaries', ['summary_date'], unique=False)
    _index('ix_summaries_patient_date', 'daily_summaries', ['patient_id', 'summary_date'], unique=False)
    _table('daily_triage_scores',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('summary_date', sa.Date(), nullable=False),
    sa.Column('priority_score', sa.Integer(), nullable=False),
    sa.Column('tier', sa.String(length=24), nullable=False),
    sa.Column('streak_days', sa.Integer(), nullable=False),
    sa.Column('headline_summary', sa.String(length=300), nullable=False),
    sa.Column('triggered_reasons', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('metric_z_scores', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('call_status', sa.String(length=32), nullable=False),
    sa.Column('cached_ai_summaries', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('computed_at_utc', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('patient_id', 'summary_date', name='uq_patient_triage_date')
    )
    _index('ix_triage_clinic_date_score', 'daily_triage_scores', ['clinic_id', 'summary_date', 'priority_score'], unique=False)
    _table('device_connections',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('latest_day', sa.Date(), nullable=True),
    sa.Column('provider_last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'provider')
    )
    _table('dexcom_connections',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('encrypted_tokens', sa.String(length=4000), nullable=False),
    sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('connected_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('synced_through', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=200), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id')
    )
    _index(op.f('ix_dexcom_connections_clinic_id'), 'dexcom_connections', ['clinic_id'], unique=False)
    _table('forum_comments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('post_id', sa.String(length=36), nullable=False),
    sa.Column('parent_id', sa.String(length=36), nullable=True),
    sa.Column('body', sa.String(length=5000), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_name', sa.String(length=160), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('author_name', sa.String(length=160), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('score', sa.Integer(), nullable=False),
    sa.Column('reports', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['forum_posts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_forum_comment_post', 'forum_comments', ['post_id', 'created_at'], unique=False)
    _table('glucose_daily',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('readings', sa.Integer(), nullable=False),
    sa.Column('mean_mg_dl', sa.Float(), nullable=False),
    sa.Column('sd_mg_dl', sa.Float(), nullable=False),
    sa.Column('time_in_range_pct', sa.Float(), nullable=False),
    sa.Column('time_below_pct', sa.Float(), nullable=False),
    sa.Column('time_very_low_pct', sa.Float(), nullable=False),
    sa.Column('time_above_pct', sa.Float(), nullable=False),
    sa.Column('min_mg_dl', sa.Float(), nullable=False),
    sa.Column('max_mg_dl', sa.Float(), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('patient_id', 'day', name='uq_glucose_patient_day')
    )
    _index(op.f('ix_glucose_daily_clinic_id'), 'glucose_daily', ['clinic_id'], unique=False)
    _index(op.f('ix_glucose_daily_patient_id'), 'glucose_daily', ['patient_id'], unique=False)
    _table('lab_documents',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('filename', sa.String(length=200), nullable=False),
    sa.Column('encrypted_content', sa.LargeBinary(), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('pages', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('extracted', sa.Integer(), nullable=False),
    sa.Column('lab_name', sa.String(length=60), nullable=True),
    sa.Column('uploaded_by', sa.String(length=64), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_lab_documents_clinic_id'), 'lab_documents', ['clinic_id'], unique=False)
    _index(op.f('ix_lab_documents_patient_id'), 'lab_documents', ['patient_id'], unique=False)
    _table('lab_feed_messages',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('feed_id', sa.String(length=36), nullable=False),
    sa.Column('control_id', sa.String(length=64), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=True),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('matched_by', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['feed_id'], ['lab_feeds.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('feed_id', 'control_id', name='uq_lab_feed_control')
    )
    _index('ix_lab_feed_msg_status', 'lab_feed_messages', ['clinic_id', 'status', 'received_at'], unique=False)
    _table('lab_results',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('value', sa.Float(), nullable=True),
    sa.Column('value_text', sa.String(length=120), nullable=True),
    sa.Column('unit', sa.String(length=40), nullable=True),
    sa.Column('ref_low', sa.Float(), nullable=True),
    sa.Column('ref_high', sa.Float(), nullable=True),
    sa.Column('ref_text', sa.String(length=80), nullable=True),
    sa.Column('flag', sa.String(length=8), nullable=True),
    sa.Column('collected_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('source', sa.String(length=12), nullable=False),
    sa.Column('source_ref', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('document_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('confirmed_by', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('clinic_id', 'source_ref', name='uq_lab_source_ref')
    )
    _index('ix_lab_patient_code', 'lab_results', ['clinic_id', 'patient_id', 'code', 'collected_at'], unique=False)
    _table('mobile_device_tokens',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash')
    )
    _index(op.f('ix_mobile_device_tokens_patient_id'), 'mobile_device_tokens', ['patient_id'], unique=False)
    _table('mobile_pairings',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('provider', sa.String(length=20), nullable=False),
    sa.Column('code_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'provider'),
    sa.UniqueConstraint('code_hash')
    )
    _table('monitoring_plan_revisions',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('owner_id', sa.String(length=64), nullable=False),
    sa.Column('owner_name', sa.String(), nullable=False),
    sa.Column('cadence', sa.String(length=16), nullable=False),
    sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('effective_date', sa.Date(), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=True),
    sa.Column('author_name', sa.String(length=160), nullable=True),
    sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'revision')
    )
    _table('outreach_attempts',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinician_id', sa.String(length=64), nullable=False),
    sa.Column('summary_date', sa.Date(), nullable=False),
    sa.Column('outcome', sa.String(length=24), nullable=False),
    sa.Column('next_step', sa.String(length=500), nullable=False),
    sa.Column('attempted_at_utc', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_attempt_patient_report_time', 'outreach_attempts', ['patient_id', 'summary_date', 'attempted_at_utc'], unique=False)
    _table('patient_daily_checkins',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('log_date', sa.Date(), nullable=False),
    sa.Column('energy_rating', sa.Integer(), nullable=True),
    sa.Column('soreness_rating', sa.Integer(), nullable=True),
    sa.Column('stress_rating', sa.Integer(), nullable=True),
    sa.Column('lifestyle_tags', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('symptoms', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('free_text_note', sa.String(length=500), nullable=True),
    sa.Column('logged_at_utc', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('patient_id', 'log_date', name='uq_patient_checkin_date')
    )
    _index('ix_checkins_patient_date', 'patient_daily_checkins', ['patient_id', 'log_date'], unique=False)
    _index(op.f('ix_patient_daily_checkins_clinic_id'), 'patient_daily_checkins', ['clinic_id'], unique=False)
    _index(op.f('ix_patient_daily_checkins_log_date'), 'patient_daily_checkins', ['log_date'], unique=False)
    _table('patient_documents',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('filename', sa.String(length=200), nullable=False),
    sa.Column('content_type', sa.String(length=80), nullable=False),
    sa.Column('encrypted_content', sa.LargeBinary(), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('uploaded_by', sa.String(length=64), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_patient_documents_clinic_id'), 'patient_documents', ['clinic_id'], unique=False)
    _index(op.f('ix_patient_documents_patient_id'), 'patient_documents', ['patient_id'], unique=False)
    _table('patient_external_ids',
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('system', sa.String(length=200), nullable=False),
    sa.Column('value', sa.String(length=128), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('clinic_id', 'system', 'value')
    )
    _index(op.f('ix_patient_external_ids_patient_id'), 'patient_external_ids', ['patient_id'], unique=False)
    _table('patient_invitations',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash')
    )
    _index(op.f('ix_patient_invitations_patient_id'), 'patient_invitations', ['patient_id'], unique=False)
    _table('patient_sessions',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash')
    )
    _index(op.f('ix_patient_sessions_patient_id'), 'patient_sessions', ['patient_id'], unique=False)
    _table('portal_messages',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('author_type', sa.String(length=12), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('author_name', sa.String(length=160), nullable=False),
    sa.Column('body', sa.String(length=4000), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('read_by_patient_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('read_by_staff_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ai_drafted', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_portal_thread', 'portal_messages', ['clinic_id', 'patient_id', 'created_at'], unique=False)
    _table('rounds_source_preferences',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('from_day', sa.Date(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'from_day')
    )
    _table('rule_alert_events',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('rule_id', sa.String(length=36), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('on_date', sa.Date(), nullable=False),
    sa.Column('value', sa.Float(), nullable=False),
    sa.Column('detail', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('acknowledged_by', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['rule_id'], ['alert_rules.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index(op.f('ix_rule_alert_events_rule_id'), 'rule_alert_events', ['rule_id'], unique=False)
    _index('ix_rule_event_patient', 'rule_alert_events', ['clinic_id', 'patient_id', 'on_date'], unique=False)
    _table('source_readings',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('summary_date', sa.Date(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('device_key', sa.String(length=80), nullable=False),
    sa.Column('measured', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'summary_date', 'provider', 'device_key')
    )
    _table('spot_observations',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('measured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('origin', sa.String(length=20), nullable=False),
    sa.Column('observation', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_spot_patient_time', 'spot_observations', ['clinic_id', 'patient_id', 'measured_at', 'id'], unique=False)
    _table('time_log_entries',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('staff_id', sa.String(length=64), nullable=False),
    sa.Column('staff_name', sa.String(length=160), nullable=False),
    sa.Column('logged_on', sa.Date(), nullable=False),
    sa.Column('minutes', sa.Integer(), nullable=False),
    sa.Column('activity', sa.String(length=24), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_time_log_patient', 'time_log_entries', ['clinic_id', 'patient_id', 'logged_on'], unique=False)
    _table('treatment_events',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('on_date', sa.Date(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('detail', sa.String(length=1000), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('recorded_by', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    _index('ix_treatment_patient_on', 'treatment_events', ['clinic_id', 'patient_id', 'on_date'], unique=False)
    _table('wearable_enrollments',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('clinic_id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=True),
    sa.Column('consent_text', sa.String(), nullable=False),
    sa.Column('consent_version', sa.String(length=80), nullable=False),
    sa.Column('consented_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id'),
    sa.UniqueConstraint('user_id')
    )
    _index(op.f('ix_wearable_enrollments_clinic_id'), 'wearable_enrollments', ['clinic_id'], unique=False)
    _table('wearable_history_requests',
    sa.Column('patient_id', sa.String(length=64), nullable=False),
    sa.Column('through_day', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('imported_days', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('patient_id', 'through_day')
    )


def downgrade() -> None:
    raise RuntimeError("The baseline is never rolled back: it would drop every table. Restore a snapshot instead.")
