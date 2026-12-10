"""Dexcom end to end: the patient connects from the portal (OAuth), Herald pulls EGVs in 7-day windows,
stores one consensus-metric summary per local day, rotates single-use refresh tokens, and marks the
connection "needs_reconnect" when Dexcom refuses the refresh. Staff see the 14-day CGM summary."""
import hashlib
import json
import os
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import delete, select, update

import dexcom
from dexcom import gmi, summarize
from main import app
from models import Base, DexcomConnection, GlucoseDaily, Patient, PatientSession, SessionLocal, engine

CLINIC = "clinic_dexcom_validation"
ORIGIN = "https://clinic.example"
TOKEN_KEY = Fernet.generate_key().decode()


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class DexcomTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient, token = str(uuid4()), secrets.token_urlsafe(32)
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=CLINIC, full_name="Synthetic CGM", age=61,
                           phone_e164="+15555551002", assigned_clinician_id="dr_a"))
            await db.flush()
            db.add(PatientSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), patient_id=self.patient,
                                  expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TOKEN_KEY": TOKEN_KEY, "WINSLOW_SESSION_SECRET": "s" * 40}))
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))
        self.portal = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN},
            cookies={"winslow_patient": token}))
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        # 3 days of readings every 15 minutes: 60-200 mg/dL sawtooth
        self.records = [{"systemTime": (now - timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                         "value": 60 + (i % 15) * 10, "unit": "mg/dL"} for i in range(1, 289)]
        self.calls = {"refresh_sent": [], "egv_windows": 0}
        self.refresh_ok = True

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (GlucoseDaily, DexcomConnection):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(PatientSession).where(PatientSession.patient_id == self.patient))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    def handler(self, request: httpx.Request):
        if request.url.path == "/v3/oauth2/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                assert form["code"] == "code-1" and form["client_secret"] == "secret"
                return httpx.Response(200, json={"access_token": "a1", "refresh_token": "r1", "expires_in": 7200})
            self.calls["refresh_sent"].append(form["refresh_token"])
            if not self.refresh_ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            n = len(self.calls["refresh_sent"]) + 1
            return httpx.Response(200, json={"access_token": f"a{n}", "refresh_token": f"r{n}", "expires_in": 7200})
        if request.url.path == "/v3/users/self/egvs":
            self.calls["egv_windows"] += 1
            self.calls["bearer"] = request.headers["Authorization"]
            lo, hi = request.url.params["startDate"], request.url.params["endDate"]
            return httpx.Response(200, json={"records": [r for r in self.records if lo <= r["systemTime"] < hi]})
        return httpx.Response(404)

    def mocked(self):
        real = httpx.AsyncClient
        return patch("dexcom.httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **kw, transport=httpx.MockTransport(self.handler)))

    def test_consensus_math(self):
        zone = ZoneInfo("UTC")
        days = summarize([{"systemTime": "2026-12-01T10:00:00", "value": 3.0, "unit": "mmol/L"},
                          {"systemTime": "2026-12-01T10:05:00", "value": 100},
                          {"systemTime": "2026-12-01T10:10:00", "value": 250},
                          {"systemTime": "2026-12-01T10:15:00", "value": 150}], zone)
        day = next(iter(days.values()))
        self.assertEqual(day["readings"], 4)
        self.assertEqual(day["min_mg_dl"], 54.0)  # 3.0 mmol/L x 18
        self.assertEqual((day["time_in_range_pct"], day["time_below_pct"], day["time_very_low_pct"], day["time_above_pct"]),
                         (50.0, 25.0, 0.0, 25.0))
        self.assertEqual(gmi(154), 7.0)

    async def test_connect_sync_refresh_and_reconnect(self):
        status = (await self.portal.get("/api/v1/patient/dexcom")).json()
        self.assertEqual((status["available"], status["status"]), (False, "not_connected"))

        with patch.dict(os.environ, {"DEXCOM_CLIENT_ID": "herald", "DEXCOM_CLIENT_SECRET": "secret",
                                     "DEXCOM_REDIRECT_URI": ORIGIN + "/api/v1/dexcom/callback"}), self.mocked():
            start = (await self.portal.post("/api/v1/patient/dexcom/connect")).json()
            url = urlparse(start["authorize_url"])
            self.assertEqual(url.netloc + url.path, "sandbox-api.dexcom.com/v3/oauth2/login")
            state = parse_qs(url.query)["state"][0]
            self.assertEqual(parse_qs(url.query)["scope"], ["offline_access"])

            forged = await self.staff.get("/api/v1/dexcom/callback", params={"code": "code-1", "state": state + "x"})
            self.assertTrue(forged.headers["location"].endswith("dexcom=expired"))
            back = await self.staff.get("/api/v1/dexcom/callback", params={"code": "code-1", "state": state})
            self.assertEqual((back.status_code, back.headers["location"]), (303, ORIGIN + "/portal?dexcom=connected"))
            async with SessionLocal() as db:
                stored = await db.get(DexcomConnection, self.patient)
                self.assertNotIn("a1", stored.encrypted_tokens)

            first = await dexcom.sync_all(CLINIC)
            self.assertEqual((first["connections"], first["failed"]), (1, 0))
            self.assertEqual(self.calls["egv_windows"], 2)  # 14-day first pull in two 7-day windows
            self.assertEqual(self.calls["bearer"], "Bearer a1")
            async with SessionLocal() as db:
                rows = (await db.scalars(select(GlucoseDaily).where(GlucoseDaily.patient_id == self.patient))).all()
            self.assertEqual(sum(r.readings for r in rows), 288)

            # Access token expired: the single-use refresh token is spent and the new one saved.
            async with SessionLocal.begin() as db:
                await db.execute(update(DexcomConnection).where(DexcomConnection.patient_id == self.patient)
                                 .values(access_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
            await dexcom.sync_all(CLINIC)
            self.assertEqual(self.calls["refresh_sent"], ["r1"])
            self.assertEqual(self.calls["bearer"], "Bearer a2")
            async with SessionLocal() as db:
                stored = await db.get(DexcomConnection, self.patient)
                tokens = json.loads(Fernet(TOKEN_KEY.encode()).decrypt(stored.encrypted_tokens.encode()))
            self.assertEqual(tokens["refresh_token"], "r2")

            # Dexcom refuses the refresh: the patient is asked to reconnect; nothing is shown as normal.
            self.refresh_ok = False
            async with SessionLocal.begin() as db:
                await db.execute(update(DexcomConnection).where(DexcomConnection.patient_id == self.patient)
                                 .values(access_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
            await dexcom.sync_all(CLINIC)
            mine = (await self.portal.get("/api/v1/patient/dexcom")).json()
            self.assertEqual(mine["status"], "needs_reconnect")

        chart = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/glucose")).json()
        self.assertEqual(chart["connection"]["status"], "needs_reconnect")
        summary = chart["summary"]
        self.assertAlmostEqual(summary["time_below_pct"], 100 / 15, delta=1.5)  # only 60 is below 70
        self.assertAlmostEqual(summary["time_in_range_pct"], 100 * 12 / 15, delta=1.5)  # 70..180 is 12 of 15 steps
        self.assertEqual(summary["gmi_pct"], gmi(summary["mean_mg_dl"]))
        self.assertEqual(chart["targets"]["time_in_range_pct"], 70)

        await self.portal.post("/api/v1/patient/dexcom/disconnect")
        self.assertEqual((await self.portal.get("/api/v1/patient/dexcom")).json()["status"], "not_connected")
