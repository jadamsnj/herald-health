"""Add access, connection registry, and ingestion tables without reseeding."""
import asyncio
from sqlalchemy import text
from models import engine, WearableReceipt, PatientInvitation, PatientSession, WearableEnrollment, PipelineRun, DeviceConnection, SourceReading, WearableHistoryRequest, RoundsSourcePreference, MobilePairing, MonitoringPlanRevision, SpotObservation, DeliveryOutbox
async def upgrade():
    async with engine.begin() as conn:
        for model in (WearableReceipt, PatientInvitation, PatientSession, WearableEnrollment, PipelineRun, DeviceConnection, SourceReading, WearableHistoryRequest, RoundsSourcePreference, MobilePairing, MonitoringPlanRevision, SpotObservation, DeliveryOutbox):
            await conn.run_sync(model.__table__.create, checkfirst=True)
        await conn.execute(text("ALTER TABLE device_connections ADD COLUMN IF NOT EXISTS provider_last_synced_at TIMESTAMPTZ"))
        # Preserve existing projections with their original source and observation time.
        await conn.execute(text("""
            INSERT INTO source_readings (patient_id, summary_date, provider, device_key, observed_at, measured)
            SELECT patient_id, summary_date, provider, coalesce(device_id, ''), last_sync_utc,
                   (to_jsonb(d) - ARRAY['id','clinic_id','patient_id','summary_date','provider','device_id','last_sync_utc']) ||
                   jsonb_build_object('hrv_method', CASE WHEN hrv_rmssd_ms IS NOT NULL THEN 'rmssd' END,
                                      'wear_time_hours', CASE WHEN provider LIKE 'ow:%' AND wear_time_hours=0
                                                             THEN NULL ELSE wear_time_hours END)
            FROM daily_summaries d ON CONFLICT DO NOTHING
        """))
    await engine.dispose()
if __name__ == "__main__":
    asyncio.run(upgrade())
