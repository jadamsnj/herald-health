"""Clinic network provisioning, per-clinic settings, the PHI access log, rate limits, the AWS BAA gate
on cloud AI and the security readiness checks. Synthetic data, disposable PostgreSQL only."""
import os
import tempfile
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select

import hipaa
from bedrock_agent import model_credentials_configured
from clinic_admin import allowed_providers, provision
from main import app
from models import (AuditEvent, Base, BPAlert, ClinicianNotification, ClinicProfile, DigestSubscription, Patient,
                    RateLimitBucket, SessionLocal, SpotObservation, engine)
from provision_clinic import main as provision_cli
from spot_observations import Observation, Source, record

CLINIC = "clinic_admin_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class ClinicAdminAndHipaaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient_id = str(uuid4())
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient_id, clinic_id=CLINIC, full_name="Synthetic Admin", age=66,
                           phone_e164="+15555550311", assigned_clinician_id="dr_admin"))
            db.add(DigestSubscription(clinician_id="dr_admin", clinic_id=CLINIC, channels=["web"], role="on_call",
                                      updated_at=datetime.now(ZONE)))
        self.env = self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_admin",
            "WINSLOW_DEMO_ROLE": "admin", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York",
            "WINSLOW_AUDIT_LOG": "true", "BEDROCK_PORTAL_MODEL_ID": "", "WINSLOW_ASSISTANT_DAILY_LIMIT": "2"}))
        transport = httpx.ASGITransport(app=app)
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(base_url=ORIGIN, transport=transport,
                                                                    headers={"Origin": ORIGIN}))
        self.patient = await self.enterAsyncContext(httpx.AsyncClient(base_url=ORIGIN, transport=transport,
                                                                      headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AuditEvent, BPAlert, ClinicianNotification, DigestSubscription, SpotObservation):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(ClinicProfile).where(ClinicProfile.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
            await db.execute(delete(RateLimitBucket))
        await engine.dispose()

    async def provisioned(self, **extra):
        async with SessionLocal.begin() as db:
            return await provision(db, clinic=CLINIC, display_name="Validation Family Medicine", short_name="Validation",
                                   tz="America/Chicago", public_url=ORIGIN, created_by="herald_ops",
                                   providers=["apple", "whoop"], **extra)

    async def test_provision_and_customize_clinic(self):
        before = (await self.staff.get("/api/v1/clinic/branding")).json()
        self.assertFalse(before["provisioned"])
        await self.provisioned()
        with self.assertRaises(ValueError):
            await self.provisioned()  # second run needs update=True
        with self.assertRaises(ValueError):
            async with SessionLocal.begin() as db:
                await provision(db, clinic="Bad Id", display_name="x", short_name="x", tz="America/Chicago",
                                public_url=ORIGIN, created_by="ops")

        brand = (await self.patient.get("/api/v1/clinic/branding")).json()
        self.assertEqual((brand["display_name"], brand["provisioned"]), ("Validation Family Medicine", True))

        # Clinic admin tightens the very-high threshold; out-of-range values are refused.
        bad = await self.staff.put("/api/v1/admin/clinic", json={"bp_alert_config": {"urgent_systolic": 260}})
        self.assertEqual(bad.status_code, 422)
        ok = await self.staff.put("/api/v1/admin/clinic", json={"bp_alert_config": {"urgent_systolic": 170},
                                                                "accent_color": "#0f766e", "enabled_providers": ["whoop"]})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["bp_alert_config"], {"urgent_systolic": 170})
        async with SessionLocal.begin() as db:
            self.assertEqual(await allowed_providers(db), {"whoop"})
            patient = await db.get(Patient, self.patient_id)
            await record(db, patient, "companion", Observation(
                event_id="t1", kind="blood_pressure", unit="mmHg", source=Source(provider="apple"),
                measured_at=datetime.combine(datetime.now(ZONE).date(), time(7), ZONE), systolic=172, diastolic=96))
        alerts = (await self.staff.get("/api/v1/doctor/alerts")).json()["alerts"]
        self.assertEqual([a["kind"] for a in alerts], ["urgent"])

        # Only administrators reach admin settings.
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            self.assertEqual((await self.staff.get("/api/v1/admin/clinic")).status_code, 403)
            self.assertEqual((await self.staff.get("/api/v1/admin/audit")).status_code, 403)

    async def test_access_log_records_who_touched_which_patient(self):
        await self.staff.get(f"/api/v1/doctor/patients/{self.patient_id}/notes")
        invite = (await self.staff.post("/api/v1/onboarding/invite", json={"patient_id": self.patient_id})).json()
        await self.patient.post("/api/v1/onboarding/exchange", json={"token": invite["invite_url"].split("#token=")[1]})
        info = (await self.patient.get("/api/v1/patient/session")).json()
        await self.patient.post("/api/v1/patient/consent", json={"accepted": True, "version": info["consent_version"]})
        await self.patient.get("/api/v1/patient/my-data")
        stranger = httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app))
        self.assertEqual((await stranger.get("/api/v1/patient/my-data")).status_code, 401)
        await stranger.aclose()

        log = (await self.staff.get("/api/v1/admin/audit", params={"patient_id": self.patient_id})).json()["events"]
        seen = {(e["actor_type"], e["method"], e["route"]) for e in log}
        self.assertIn(("staff", "GET", "/api/v1/doctor/patients/{patient_id}/notes"), seen)
        self.assertIn(("patient", "GET", "/api/v1/patient/my-data"), seen)
        self.assertTrue(all(e["status_code"] < 400 for e in log))
        async with SessionLocal() as db:
            denied = (await db.scalars(select(AuditEvent).where(AuditEvent.clinic_id == CLINIC,
                                                                AuditEvent.status_code == 401))).all()
        self.assertEqual([(d.actor_type, d.route) for d in denied], [("anonymous", "/api/v1/patient/my-data")])
        self.assertTrue(all(d.client_ip_hash is None or len(d.client_ip_hash) == 64 for d in denied))

        # The assistant has a daily per-patient limit shared by every API worker.
        for _ in range(2):
            self.assertEqual((await self.patient.post("/api/v1/patient/assistant", json={"question": "hi"})).status_code, 200)
        limited = await self.patient.post("/api/v1/patient/assistant", json={"question": "hi"})
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

    async def test_sign_in_link_needs_this_sites_page_and_is_rate_limited(self):
        foreign = await self.patient.post("/api/v1/portal/sign-in-link", json={"phone_e164": "+15555550311"},
                                          headers={"Origin": "https://elsewhere.example"})
        self.assertEqual(foreign.status_code, 403)
        codes = [(await self.patient.post("/api/v1/portal/sign-in-link", json={"phone_e164": "+15555550399"})).status_code
                 for _ in range(6)]
        self.assertEqual(codes, [200] * 5 + [429])


class SecurityReadinessTests(unittest.TestCase):
    PRODUCTION = {
        "WINSLOW_AUTH_MODE": "cognito", "WINSLOW_PUBLIC_URL": "https://riverside.example",
        "WINSLOW_SESSION_SECRET": "s" * 40, "WINSLOW_JOB_TOKEN": "j" * 40,
        "WINSLOW_DELIVERY_KEY": "x2bm0bMqOaQ7FOnDZ5I9TbpGDOFE3BYexjXUJ8BOYmY=",
        "DATABASE_URL": "postgresql+asyncpg://herald_app:pw@db.example:5432/herald?ssl=require",
        "WINSLOW_DB_ENCRYPTED_AT_REST": "true", "WINSLOW_AWS_BAA_SIGNED": "true", "WINSLOW_CLINIC_ID": "clinic_riverside_pc",
        "OPEN_WEARABLES_URL": "https://ow.example", "WINSLOW_AUDIT_LOG": "true",
    }

    def test_production_settings_pass_and_gaps_block_start(self):
        with patch.dict(os.environ, self.PRODUCTION, clear=True):
            self.assertEqual(hipaa.failures(), [])
        with patch.dict(os.environ, {**self.PRODUCTION, "WINSLOW_AWS_BAA_SIGNED": "false", "WINSLOW_ENV": "production",
                                     "DATABASE_URL": "postgresql+asyncpg://u:pw@db:5432/herald"}, clear=True):
            names = {c["check"] for c in hipaa.failures()}
            self.assertEqual(names, {"AWS BAA", "database TLS"})
            with self.assertRaises(RuntimeError):
                hipaa.enforce_on_startup()

    def test_cloud_ai_waits_for_the_baa(self):
        with patch.dict(os.environ, {**self.PRODUCTION, "AWS_PROFILE": "herald", "WINSLOW_AWS_BAA_SIGNED": "false"}, clear=True):
            self.assertFalse(model_credentials_configured())
        with patch.dict(os.environ, {**self.PRODUCTION, "AWS_PROFILE": "herald"}, clear=True):
            self.assertTrue(model_credentials_configured())
        with patch.dict(os.environ, {"WINSLOW_AUTH_MODE": "demo", "AWS_PROFILE": "herald"}, clear=True):
            self.assertTrue(model_credentials_configured())

    def test_provision_cli_writes_settings_without_secrets(self):
        import asyncio
        with tempfile.TemporaryDirectory() as out:
            code = asyncio.run(provision_cli(["--clinic-id", "clinic_riverside_pc", "--name", "Riverside Primary Care",
                                              "--url", "https://riverside.example", "--operator", "ops",
                                              "--providers", "apple,whoop", "--out", out, "--env-only"]))
            self.assertEqual(code, 0)
            text = (Path(out) / "clinic_riverside_pc" / "clinic.env").read_text()
        self.assertIn("WINSLOW_CLINIC_ID=clinic_riverside_pc", text)
        self.assertIn("WINSLOW_MOBILE_PROVIDERS=apple", text)
        self.assertIn("WINSLOW_AWS_BAA_SIGNED=false", text)
        self.assertNotRegex(text, r"(?m)^WINSLOW_SESSION_SECRET=|^WINSLOW_JOB_TOKEN=|^WINSLOW_DELIVERY_KEY=")
