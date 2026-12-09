"""Synthetic spot checks through the application on a disposable PostgreSQL database."""
import base64
import json
import os
import secrets
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import delete
from svix.webhooks import Webhook

from main import app
from models import Base, Patient, SessionLocal, WearableEnrollment, WearableReceipt, engine


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class SpotObservationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        self.clinic, self.patient, self.remote, self.outside = [str(uuid4()) for _ in range(4)]
        self.origin = "http://localhost:3024"
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        self.enterContext(patch.dict(os.environ, WINSLOW_AUTH_MODE="demo", WINSLOW_CLINIC_ID=self.clinic,
                                     WINSLOW_PUBLIC_URL=self.origin, WINSLOW_TIMEZONE="America/New_York",
                                     OPEN_WEARABLES_URL="https://fixture.invalid", OPEN_WEARABLES_API_KEY="fixture",
                                     OPEN_WEARABLES_WEBHOOK_SECRET=self.secret))
        self.path = f"/api/v1/doctor/patients/{self.patient}/spot-observations"
        self.client = httpx.AsyncClient(base_url=self.origin, transport=httpx.ASGITransport(app=app),
                                        headers={"origin": self.origin})
        self.addAsyncCleanup(self.client.aclose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with SessionLocal.begin() as db:
            for patient, clinic in [(self.patient, self.clinic), (self.outside, "outside")]:
                db.add(Patient(id=patient, clinic_id=clinic, full_name="Synthetic spot-check patient",
                               age=50, phone_e164="+15555550100", assigned_clinician_id="dr_patel_01"))
        self.source = {"provider": "synthetic_cuff", "device_model": "Test cuff", "device_id": "private-cuff-serial"}
        self.bp = {"event_id": "example-1", "kind": "blood_pressure", "source": self.source,
                   "measured_at": "2026-12-02T23:55:00-05:00", "unit": "mmHg", "systolic": 122, "diastolic": 78}

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(Patient).where(Patient.id.in_([self.patient, self.outside])))
            await db.execute(delete(WearableReceipt).where(WearableReceipt.id.startswith(self.patient)))
        await engine.dispose()

    async def consent(self):
        async with SessionLocal.begin() as db:
            db.add(WearableEnrollment(patient_id=self.patient, clinic_id=self.clinic, user_id=self.remote,
                                      consent_version="test", consent_text="synthetic",
                                      consented_at=datetime.now(timezone.utc)))

    async def chart(self, **params):
        response = await self.client.get(self.path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_clinic_consent_paired_bp_and_validation(self):
        self.assertIn((await self.client.post(self.path, json=self.bp)).status_code, [403, 409])
        await self.consent()
        outside = self.path.replace(self.patient, self.outside)
        self.assertEqual((await self.client.post(outside, json=self.bp)).status_code, 404)
        with patch.dict(os.environ, WINSLOW_AUTH_MODE="cognito"):
            self.assertEqual((await self.client.post(self.path, json=self.bp)).status_code, 401)
        for change in ({"diastolic": None}, {"systolic": None}, {"unit": "kg"},
                       {"measured_at": "2026-12-02T23:55:00"}, {"weight": 55}):
            self.assertEqual((await self.client.post(self.path, json=dict(self.bp, **change))).status_code, 422)
        response = await self.client.post(self.path, json=self.bp)
        self.assertEqual(response.json()["status"], "recorded", response.text)
        self.assertEqual((await self.client.post(self.path, json=self.bp)).json()["status"], "already_recorded")
        self.assertEqual((await self.client.post(self.path, json=dict(self.bp, systolic=130))).status_code, 409)
        self.assertEqual(len((await self.chart(as_of="2026-12-02"))["observations"]), 1)
        self.assertEqual((await self.chart(as_of="2026-12-01"))["observations"], [])
        async with SessionLocal.begin() as db:
            (await db.get(WearableEnrollment, self.patient)).revoked_at = datetime.now(timezone.utc)
        self.assertIn((await self.client.post(self.path, json=dict(self.bp, event_id="after"))).status_code, [403, 409])

    async def test_weight_units_order_and_device_identity(self):
        await self.consent()
        weight = {"event_id": "scale-1", "kind": "weight", "weight": 154, "unit": "lb",
                  "measured_at": "2026-12-02T09:00:00Z",
                  "source": {"provider": "clinic_scale", "device_id": "private-scale-a"}}
        for obj in [weight, dict(weight, source={"provider": "clinic_scale", "device_id": "private-scale-b"}),
                    dict(weight, event_id="scale-old", unit="kg", weight=72, measured_at="2026-11-29T09:00:00Z")]:
            response = await self.client.post(self.path, json=obj)
            self.assertEqual(response.json()["status"], "recorded", response.text)
        self.assertEqual((await self.client.post(self.path, json=dict(weight, unit="g"))).status_code, 422)
        chart = await self.chart(as_of="2026-12-02", limit=2)
        self.assertEqual(len(chart["observations"]), 2)
        self.assertTrue(chart["has_more"])
        self.assertEqual({(x["weight"], x["unit"]) for x in chart["observations"]}, {(154, "lb")})
        self.assertEqual(len({x["source"]["device_key"] for x in chart["observations"]}), 2)
        self.assertNotIn("private-scale", json.dumps(chart))
        older = (await self.chart(as_of="2026-11-30"))["observations"]
        self.assertEqual(len(older), 1)
        self.assertEqual(datetime.fromisoformat(older[0]["measured_at"]).day, 29)

    async def signed(self, suffix, event):
        now = datetime.now(timezone.utc)
        key = self.patient + suffix
        body = json.dumps(event)
        return await self.client.post("/api/v1/webhooks/open-wearables", content=body, headers={
            "svix-id": key, "svix-timestamp": str(int(now.timestamp())), "content-type": "application/json",
            "svix-signature": Webhook(self.secret).sign(key, now, body)})

    async def test_signed_wakeup_reads_authenticated_instant_weight(self):
        await self.consent()
        stamp = "2026-12-02T15:00:00Z"
        event = {"type": "series.weight.created", "data": {"user_id": self.remote, "provider": "withings",
                 "series_type": "weight", "sample_count": 1, "start_time": stamp, "end_time": stamp,
                 "samples": [{"timestamp": stamp, "value": 999}], "sync": None}}
        source = {"provider": "withings", "source": "withings", "device": "Scale", "device_id": "private-scale"}
        row = {"timestamp": stamp, "zone_offset": "-05:00", "type": "weight", "value": 73.5, "unit": "kg",
               "source": source, "is_daily_total": None, "window_seconds": None, "period_end": None,
               "computed_by": None, "stats": None}
        active = True
        calls = []

        def upstream(request):
            self.assertEqual(request.headers["X-Open-Wearables-API-Key"], "fixture")
            if request.url.path == f"/api/v1/users/{self.remote}/connections":
                rows = [{"provider": "withings", "user_id": self.remote, "status": "active"}] if active else []
                return httpx.Response(200, json=rows)
            self.assertEqual(request.url.path, f"/api/v1/users/{self.remote}/timeseries")
            self.assertEqual(request.url.params["provider"], "withings")
            if request.url.params.get("types") == "blood_pressure_systolic,blood_pressure_diastolic":
                # v2.7.4 imports cuff pairs; this fixture account has no blood pressure samples.
                calls.append(request.url)
                return httpx.Response(200, json={"data": [], "pagination": {"has_more": False}})
            self.assertEqual(request.url.params.get_list("types"), ["weight"])
            self.assertEqual(request.url.params.get("resolution", "raw"), "raw")
            self.assertEqual(request.url.params.get("source_selection", "all"), "all")
            calls.append(request.url)
            return httpx.Response(200, json={"data": [row], "pagination": {"has_more": False}})

        client_class = httpx.AsyncClient
        with patch("httpx.AsyncClient", side_effect=lambda **kw: client_class(
                transport=httpx.MockTransport(upstream), **kw)):
            unsigned = await self.client.post("/api/v1/webhooks/open-wearables", json=event)
            self.assertEqual(unsigned.status_code, 401)
            reply = await self.signed("-weight", event)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertTrue(calls)
            count = len(calls)
            self.assertEqual((await self.signed("-weight", event)).json()["status"], "already_processed")
            self.assertEqual(len(calls), count)
            observations = (await self.chart(as_of="2026-12-02"))["observations"]
            self.assertEqual(len(observations), 1)
            observation = observations[0]
            self.assertEqual((observation["weight"], observation["unit"], observation["quality"]), (73.5, "kg", None))
            self.assertEqual(observation["origin"], "open_wearables")
            self.assertEqual(observation["source"]["provider"], "withings")
            self.assertEqual(datetime.fromisoformat(observation["measured_at"]), datetime.fromisoformat(stamp))
            row["value"] = 75
            self.assertEqual((await self.signed("-conflict", event)).status_code, 409)
            row["value"] = 73.5
            row["window_seconds"] = 60
            self.assertEqual((await self.signed("-window", event)).status_code, 503)
            row["window_seconds"] = None
            row["source"] = dict(source, provider="other")
            self.assertEqual((await self.signed("-wrong-provider", event)).status_code, 502)
            row["source"] = source
            row["unit"] = "lb"
            # v2.7.4 accepts lb; the same instant re-reported in another unit conflicts with the stored kg reading.
            self.assertEqual((await self.signed("-unit", event)).status_code, 409)
            row["unit"] = "kg"
            self.assertEqual((await self.signed("-window", event)).status_code, 200)
            count = len(calls)
            for metric in ["blood_pressure_systolic", "blood_pressure_diastolic"]:
                fragment = dict(event, type="series." + metric + ".created",
                                data=dict(event["data"], series_type=metric))
                # No cuff pair upstream yet: Herald asks Svix to retry instead of dropping the event.
                self.assertEqual((await self.signed("-" + metric, fragment)).status_code, 503)
            self.assertEqual(len((await self.chart(as_of="2026-12-02"))["observations"]), 1)
            count = len(calls)
            active = False
            response = await self.signed("-after-revocation", event)
            self.assertIn(response.status_code, [200, 409, 410], response.text)
            self.assertEqual(len(calls), count)
