"""Exercise pairing at its real API boundaries using a disposable database and synthetic SDK credentials."""
import asyncio
import base64
import secrets
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from test_provider_period_fixture import period, sleep_event

import httpx
from sqlalchemy import delete, select, update

from svix.webhooks import Webhook
from main import app
from models import SourceReading, WearableReceipt, Base, DeviceConnection, MobilePairing, Patient, SessionLocal, engine


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class MobilePairingTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_single_use_exchange_and_revoke(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        patient, remote = str(uuid4()), str(uuid4())
        external = "winslow:clinic_sj_sports_med:" + patient
        clinic = "https://clinic.example"
        real_client = httpx.AsyncClient
        available = True
        minted = []
        message_id = "phone-" + patient
        secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        report_date = datetime.now(timezone.utc).date().isoformat()
        def upstream(request):
            path = request.url.path
            if path.endswith("/token"):
                self.assertEqual(path, f"/api/v1/users/{remote}/token")
                self.assertNotIn("X-Open-Wearables-API-Key", request.headers)
                self.assertEqual(json.loads(request.content), {"app_id":"test-id","app_secret":"test-secret"})
                if not available:
                    return httpx.Response(503)
                minted.append(remote)
                return httpx.Response(200, json={"access_token":"test-access","refresh_token":"test-refresh","token_type":"bearer"})
            self.assertEqual(request.headers["X-Open-Wearables-API-Key"], "test-key")
            if path.endswith("/providers"):
                options = [] if request.url.params.get("cloud_only") == "true" else [
                    {"provider":"apple","name":"Apple Health","credentials_configured":True,"is_enabled":True,"has_cloud_api":False}]
                return httpx.Response(200, json=options)
            if path.endswith("/users"):
                return httpx.Response(200, json={"items":[{"id":remote,"external_user_id":external}]})
            if path.endswith("/connections"):
                return httpx.Response(200,json=[{"user_id":remote,"provider":"apple","status":"active"}])
            source = {"provider":"apple","source":"Apple Health","device":"Test Watch"}
            if path.endswith("/timeseries"):
                row = period(report_date, source, "heart_rate_variability_sdnn", "ms", 61)
                return httpx.Response(200,json={"data":[row],"pagination":{"has_more":False}})
            if path.endswith("/events/sleep"):
                row = sleep_event(report_date, source, 411)
                return httpx.Response(200,json={"data":[row],"pagination":{"has_more":False}})
            self.fail(path)
        settings = {"WINSLOW_PUBLIC_URL":clinic, "WINSLOW_AUTH_MODE":"demo", "WINSLOW_MOBILE_PROVIDERS":"apple,health_connect",
                    "OPEN_WEARABLES_SDK_APP_ID":"test-id","OPEN_WEARABLES_SDK_APP_SECRET":"test-secret",
                    "OPEN_WEARABLES_URL":"https://ow.example","OPEN_WEARABLES_API_KEY":"test-key","OPEN_WEARABLES_WEBHOOK_SECRET":secret}
        def service_client(*args, **kwargs):
            return real_client(*args, **kwargs, transport=httpx.MockTransport(upstream))
        try:
            async with SessionLocal.begin() as db:
                db.add(Patient(id=patient,clinic_id="clinic_sj_sports_med",full_name="Test Phone",age=40,
                               phone_e164="+15555550101",assigned_clinician_id="dr_patel_01"))
            with patch.dict(os.environ,settings), patch("httpx.AsyncClient",side_effect=service_client):
                transport = httpx.ASGITransport(app=app)
                async with (real_client(base_url=clinic,transport=transport,headers={"Origin":clinic}) as browser,
                            real_client(base_url=clinic,transport=transport) as phone):
                    issue = "/api/v1/patient/mobile-pairing"
                    exchange = "/api/v1/mobile/exchange"
                    payload = {"provider":"apple"}
                    self.assertEqual((await browser.post(issue,json=payload)).status_code,401)
                    invited = (await browser.post("/api/v1/onboarding/invite",json={"patient_id":patient})).json()
                    await browser.post("/api/v1/onboarding/exchange",json={"token":invited["invite_url"].split("#token=")[1]})
                    self.assertEqual((await browser.post(issue,json=payload)).status_code,403)
                    info=(await browser.get("/api/v1/patient/session")).json()
                    await browser.post("/api/v1/patient/consent",json={"accepted":True,"version":info["consent_version"]})
                    choices=(await browser.get("/api/v1/patient/providers")).json()
                    self.assertEqual(choices, [{"id":"apple","name":"Apple Health","lane":"mobile_hub"}])
                    with patch.dict(os.environ,{"WINSLOW_MOBILE_PROVIDERS":""}):
                        self.assertEqual((await browser.get("/api/v1/patient/providers")).json(),[])
                        self.assertEqual((await browser.post(issue,json=payload)).status_code,409)
                    async def new_code():
                        reply = await browser.post(issue,json=payload)
                        self.assertEqual(reply.status_code,200,reply.text)
                        return dict(payload,code=reply.json()["code"])
                    old, fresh = await new_code(), await new_code()
                    self.assertEqual((await phone.post(exchange,json=old)).status_code,401)
                    self.assertEqual((await phone.post(exchange,json=dict(fresh,provider="health_connect"))).status_code,401)
                    self.assertEqual((await phone.post(exchange,json=dict(fresh,current_user=str(uuid4())))).status_code,409)
                    available=False
                    self.assertEqual((await phone.post(exchange,json=fresh)).status_code,502)
                    available=True
                    replies=await asyncio.gather(*(phone.post(exchange,json=fresh) for _ in range(2)))
                    self.assertEqual(sorted(r.status_code for r in replies),[200,401])
                    answer=next(r for r in replies if r.status_code==200)
                    self.assertEqual(set(answer.json()),{"userId","origin","accessToken","refreshToken","provider"})
                    self.assertEqual(answer.json()["userId"],remote)
                    self.assertEqual(answer.headers["Cache-Control"],"no-store")
                    self.assertEqual(minted,[remote])
                    async with SessionLocal() as db:
                        self.assertEqual((await db.get(DeviceConnection,(patient,"apple"))).status,"pending")
                    rows = (await browser.post("/api/v1/patient/refresh-connections",json={})).json()
                    self.assertEqual(rows[0]["status"],"Linked · waiting for first reading")
                    now = datetime.now(timezone.utc)
                    raw = json.dumps({"type":"sleep.created","data":{"user_id":remote,"start_time":now.isoformat(),"end_time":now.isoformat()}})
                    headers = {"svix-id":message_id,"svix-timestamp":str(int(now.timestamp())),
                               "svix-signature":Webhook(secret).sign(message_id,now,raw),"content-type":"application/json"}
                    delivered = await phone.post("/api/v1/webhooks/open-wearables",content=raw,headers=headers)
                    self.assertEqual(delivered.json()["dates"],[report_date])
                    async with SessionLocal() as db:
                        reading = await db.scalar(select(SourceReading).where(SourceReading.patient_id==patient))
                        self.assertEqual(reading.measured["source"]["device"],"Test Watch")
                        self.assertEqual(reading.measured["hrv_sdnn_ms"],61)
                        self.assertIsNone(reading.measured["hrv_rmssd_ms"])
                    rows=(await browser.get("/api/v1/operations")).json()["connections"]
                    self.assertEqual(next(r["latest_day"] for r in rows if r["patient_id"]==patient),report_date)
                    expired=await new_code()
                    async with SessionLocal.begin() as db:
                        await db.execute(update(MobilePairing).where(MobilePairing.patient_id==patient)
                                         .values(expires_at=datetime.now(timezone.utc)-timedelta(minutes=1)))
                    self.assertEqual((await phone.post(exchange,json=expired)).status_code,401)
                    stopped=await new_code()
                    await browser.post("/api/v1/patient/revoke",json={})
                    self.assertEqual((await phone.post(exchange,json=stopped)).status_code,401)
        finally:
            async with SessionLocal.begin() as db:
                await db.execute(delete(WearableReceipt).where(WearableReceipt.id==message_id))
                await db.execute(delete(Patient).where(Patient.id==patient))
            await engine.dispose()
