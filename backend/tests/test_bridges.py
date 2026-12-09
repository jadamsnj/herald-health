"""Run DB tests only on a disposable database: WINSLOW_INTEGRATION_TESTS=true."""
import asyncio
import base64
import json
import os
import secrets
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from test_provider_period_fixture import period, sleep_event

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import select, delete
from svix.webhooks import Webhook

from triage_engine import DailyBiometrics, score_daily_patient_summary
from wearable_observations import fetch_observations


class BridgeUnitTests(unittest.IsolatedAsyncioTestCase):
    def test_acute_flags_are_not_suppressed_by_missing_baseline_or_wear(self):
        for values in ({"spo2_pct": 88}, {"rhr_bpm": 110}, {"resp_rate_brpm": 25}):
            result = score_daily_patient_summary(DailyBiometrics(date="2026-12-02", device_source="ow:oura", **values), {}, baseline_days_available=0)
            self.assertEqual(result.tier, "ACTION_REQUIRED")
            self.assertTrue(result.triggered_reasons[0].startswith("ACUTE GUARDRAIL"))
        result = score_daily_patient_summary(DailyBiometrics(date="2026-12-02", device_source="ow:oura", spo2_pct=98), {}, baseline_days_available=0)
        self.assertEqual(result.tier, "INSUFFICIENT_DATA")

    def test_scheduled_summaries_do_not_silently_fall_back(self):
        from bedrock_agent import _invoke_summary_sync
        with patch("bedrock_agent.model_credentials_configured", return_value=False):
            with self.assertRaises(RuntimeError):
                _invoke_summary_sync({}, "soap", require_model=True)
            self.assertIsInstance(_invoke_summary_sync({"summary_date": "2026-12-02", "patient": {"tier": "MISSING_SYNC", "checkin_received": False}}, "soap"), str)

    def test_cognito_signature_audience_group_and_tenant_checks(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from types import SimpleNamespace
        from unittest.mock import Mock
        from workspace_auth import validate_id_token, clinic_id
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        issuer = "https://cognito-idp.us-east-2.amazonaws.com/test_pool"
        claims = {"sub":"clinician", "iat":datetime.now(timezone.utc), "exp":datetime.now(timezone.utc)+timedelta(minutes=10),
                  "iss":issuer, "aud":"test-client", "token_use":"id", "custom:clinic_id":clinic_id(), "cognito:groups":["winslow-clinicians"]}
        client = Mock(get_signing_key_from_jwt=Mock(return_value=SimpleNamespace(key=key.public_key())))
        with patch.dict(os.environ, {"COGNITO_ISSUER":issuer,"COGNITO_CLIENT_ID":"test-client"}), patch("workspace_auth.jwks", return_value=client):
            self.assertEqual(validate_id_token(jwt.encode(claims,key,algorithm="RS256"))["clinician_id"], "clinician")
            for changes in ({"aud":"wrong"},{"custom:clinic_id":"other"},{"token_use":"access"},{"cognito:groups":[]},{"exp":datetime.now(timezone.utc)-timedelta(hours=1)}):
                with self.assertRaises((ValueError,jwt.PyJWTError)):
                    validate_id_token(jwt.encode(dict(claims,**changes),key,algorithm="RS256"))

    async def test_summary_pagination_and_sdnn_are_not_misinterpreted(self):
        calls = []
        def handle(request):
            calls.append(request)
            if request.url.path.endswith("/events/sleep"):
                return httpx.Response(200, json={"data": [], "pagination": {"has_more": False}})
            if request.url.params.get("cursor"):
                return httpx.Response(200, json={"data": [{"timestamp":"2026-12-02T00:00:00Z","period_end":"2026-12-03T00:00:00Z","type":"heart_rate_variability_sdnn","value":63,"unit":"ms","source":{"provider":"apple"}}], "pagination":{"has_more":False}})
            return httpx.Response(200, json={"data":[],"pagination":{"has_more":True,"next_cursor":"page2"}})
        async with httpx.AsyncClient(base_url="https://ow.example",transport=httpx.MockTransport(handle)) as client:
            result=await fetch_observations(client,"user",{"apple"},date(2026,12,1),date(2026,12,2))
        self.assertEqual(len(calls),3)
        self.assertIsNone(result[0].avg_hrv_rmssd_ms)

    async def test_repeating_pagination_is_rejected(self):
        async with httpx.AsyncClient(base_url="https://ow.example",transport=httpx.MockTransport(lambda r:httpx.Response(200,json={"data":[],"pagination":{"has_more":True,"next_cursor":"same"}}))) as client:
            with self.assertRaises(ValueError):
                await fetch_observations(client,"user",{"apple"},date(2026,12,1),date(2026,12,2))


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires an explicitly disposable PostgreSQL database")
class BridgeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_invite_consent_device_webhook_checkin_pipeline_and_revocation(self):
        from main import app
        from models import Base, engine, SessionLocal, Patient, DailySummary, DailyTriageScore, PatientDailyCheckIn, WearableReceipt, WearableEnrollment, PipelineRun, DeliveryOutbox
        from patient_access import token_hash
        from workspace_auth import clinic_id
        from delivery import dispatch
        self.assertIn("validation", str(engine.url.database), "Never run against a patient/demo release database")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        origin="http://localhost:3023"
        secret="whsec_"+base64.b64encode(secrets.token_bytes(32)).decode()
        patient_id=str(uuid4()); user_id=str(uuid4()); job_token=secrets.token_urlsafe(32)
        ow_requests=[]; failed=False; seen_users=[]; remote_status='active'
        def ow(request):
            nonlocal failed
            ow_requests.append(request)
            if request.url.host=="api.telnyx.com":
                return httpx.Response(200,json={"data":{"id":"synthetic-message"}})
            self.assertEqual(request.headers.get("X-Open-Wearables-API-Key"),"fixture-key")
            if request.url.path.endswith('/oauth/providers'):
                return httpx.Response(200,json=[{"provider":"oura","name":"Oura","is_enabled":True,"has_cloud_api":True,"credentials_configured":True}])
            if request.url.path.endswith('/connections'):
                return httpx.Response(200,json=[{"provider":"oura","user_id":user_id,"status":remote_status}])
            if request.url.path.endswith('/users'):
                if request.method=="POST":
                    seen_users.append({"id":user_id,"external_user_id":json.loads(request.content)["external_user_id"]});return httpx.Response(201,json=seen_users[0])
                return httpx.Response(200,json={"items":seen_users,"total":len(seen_users)})
            if request.url.path.endswith('/authorize'):
                self.assertEqual(request.url.params['user_id'],user_id)
                return httpx.Response(200,json={"authorization_url":"https://provider.example/authorize"})
            if failed:return httpx.Response(503,json={"detail":"temporary"})
            source = {"provider": "oura"}
            day = "2026-12-02"
            if request.url.path.endswith("/timeseries"):
                rows = [period(day, source, metric, unit, value) for metric, unit, value in [
                    ("resting_heart_rate", "bpm", 70), ("heart_rate_variability_sdnn", "ms", 99),
                    ("heart_rate_variability_rmssd", "ms", 42), ("oxygen_saturation", "percent", 88),
                    ("respiratory_rate", "brpm", 15)]]
            else:
                self.assertTrue(request.url.path.endswith("/events/sleep"))
                rows = [sleep_event(day, source, 430, efficiency=92)]
            return httpx.Response(200,json={"data":rows,"pagination":{"has_more":False}})
        RealClient=httpx.AsyncClient
        def remote_client(*args,**kwargs):
            return RealClient(*args,**kwargs,transport=httpx.MockTransport(ow))
        env={"WINSLOW_AUTH_MODE":"demo","WINSLOW_PUBLIC_URL":origin,"OPEN_WEARABLES_URL":"https://ow.example","OPEN_WEARABLES_API_KEY":"fixture-key","OPEN_WEARABLES_WEBHOOK_SECRET":secret,"WINSLOW_JOB_TOKEN":job_token,"WINSLOW_DELIVERY_ENABLED":"false","WINSLOW_PREGENERATE_SUMMARIES":"false"}
        event={"type":"sleep.created","data":{"user_id":user_id,"start_time":"2026-12-01T23:00:00Z","end_time":"2026-12-02T07:00:00Z"}}
        raw=json.dumps(event)
        def signed(message_id,body=raw,at=None):
            at=at or datetime.now(timezone.utc)
            return {"svix-id":message_id,"svix-timestamp":str(int(at.timestamp())),"svix-signature":Webhook(secret).sign(message_id,at,body),"content-type":"application/json"}
        try:
            async with SessionLocal.begin() as db:
                db.add(Patient(id=patient_id,clinic_id=clinic_id(),full_name="Synthetic Bridge Patient",age=40,phone_e164="+15555550111",assigned_clinician_id="dr_patel_01"))
            with patch.dict(os.environ,env),patch('httpx.AsyncClient',side_effect=remote_client):
                async with RealClient(transport=httpx.ASGITransport(app=app),base_url=origin,headers={"origin":origin}) as client:
                    r=await client.post('/api/v1/onboarding/invite',json={"patient_id":patient_id});self.assertEqual(r.status_code,200,r.text)
                    token=r.json()['invite_url'].split('#token=')[1]
                    r=await client.post('/api/v1/onboarding/exchange',json={"token":token});self.assertEqual(r.status_code,200,r.text)
                    self.assertNotIn(token,r.text)
                    self.assertEqual((await client.post('/api/v1/onboarding/exchange',json={"token":token})).status_code,401)
                    self.assertEqual((await client.post('/api/v1/patient/device-link',json={"provider":"oura"})).status_code,403)
                    info=(await client.get('/api/v1/patient/session')).json()
                    self.assertFalse(info['consented'])
                    self.assertEqual((await client.post('/api/v1/patient/consent',json={"accepted":True,"version":"wrong"})).status_code,409)
                    r=await client.post('/api/v1/patient/consent',json={"accepted":True,"version":info['consent_version']});self.assertEqual(r.status_code,200,r.text)
                    self.assertEqual((await client.get('/api/v1/patient/providers')).json()[0]['id'],'oura')
                    r=await client.post('/api/v1/patient/device-link',json={"provider":"oura"});self.assertEqual(r.status_code,200,r.text)
                    self.assertEqual(len(seen_users),1)
                    self.assertEqual((await client.post('/api/v1/patient/device-link',json={"provider":"oura"})).status_code,200)
                    self.assertEqual(len(seen_users),1)
                    self.assertEqual((await client.get('/api/v1/patient/session')).json()['connections'][0]['status'], 'Sign-in started')
                    rows = (await client.post('/api/v1/patient/refresh-connections', json={})).json()
                    self.assertEqual(rows[0]['status'], 'Linked · waiting for first reading')
                    self.assertEqual((await client.post('/api/v1/patient/device-link', json={'provider':'disabled'})).status_code, 422)
                    remote_status = 'expired'
                    rows = (await client.post('/api/v1/patient/refresh-connections', json={})).json()
                    self.assertEqual(rows[0]['status'], 'Reconnect required')
                    remote_status = 'active'
                    checkin={"energy_rating":3,"stress_rating":2,"soreness_rating":4,"symptoms":["CHILLS"]}
                    self.assertEqual((await client.post('/api/v1/patient/check-in',json=dict(checkin,patient_id="someone_else"))).status_code,422)
                    self.assertEqual((await client.post('/api/v1/patient/check-in',json=checkin,headers={"origin":"https://other.example"})).status_code,403)
                    r=await client.post('/api/v1/patient/check-in',json=checkin);self.assertEqual(r.status_code,200,r.text)
                    self.assertTrue((await client.get('/api/v1/patient/session')).json()['checkin_received'])
                    self.assertEqual((await client.post('/api/v1/webhooks/open-wearables',content=raw)).status_code,401)
                    expired=signed('old-'+patient_id,at=datetime.now(timezone.utc)-timedelta(hours=1))
                    self.assertEqual((await client.post('/api/v1/webhooks/open-wearables',content=raw,headers=expired)).status_code,401)
                    failed=True;message_id='test-'+patient_id
                    self.assertEqual((await client.post('/api/v1/webhooks/open-wearables',content=raw,headers=signed(message_id))).status_code,502)
                    async with SessionLocal() as db:self.assertIsNone(await db.get(WearableReceipt,message_id))
                    from unittest.mock import patch as mock_patch
                    history_day = datetime(2026,12,2,14,tzinfo=timezone.utc)
                    with mock_patch('patient_access.now', return_value=history_day):
                        history = await client.post('/api/v1/patient/import-history', json={})
                        self.assertEqual(history.json()['status'], 'pending')
                    failed=False
                    r=await client.post('/api/v1/webhooks/open-wearables',content=raw,headers=signed(message_id));self.assertEqual(r.status_code,200,r.text)
                    self.assertEqual(r.json()['dates'],['2026-12-02'])
                    session = (await client.get('/api/v1/patient/session')).json()
                    self.assertEqual(session['connections'][0]['latest_day'], '2026-12-02')
                    r=await client.post('/api/v1/webhooks/open-wearables',content=raw,headers=signed(message_id));self.assertEqual(r.json()['status'],'already_processed')
                    changed=json.dumps(dict(event,type="spo2.created"))
                    self.assertEqual((await client.post('/api/v1/webhooks/open-wearables',content=changed,headers=signed(message_id,changed))).status_code,409)
                    async with SessionLocal() as db:
                        summary=await db.scalar(select(DailySummary).where(DailySummary.patient_id==patient_id))
                        self.assertEqual((summary.rhr_bpm,summary.hrv_rmssd_ms,summary.total_sleep_minutes),(70,42,430))
                        self.assertEqual(summary.wear_time_hours,0);self.assertFalse(summary.fda_cleared_device)
                        triage=await db.scalar(select(DailyTriageScore).where(DailyTriageScore.patient_id==patient_id))
                        self.assertEqual(triage.tier,"ACTION_REQUIRED")
                        self.assertIn('ACUTE GUARDRAIL',triage.headline_summary)
                    self.assertEqual((await client.post('/api/v1/jobs/run-daily-pipeline',json={})).status_code,401)
                    body={"target_date":"2026-12-02","phase":"prepare"}
                    # Ensure this fixture can exercise pipeline work on repeated local test runs.
                    async with SessionLocal.begin() as db:await db.execute(delete(PipelineRun).where(PipelineRun.id==clinic_id()+':2026-12-02:prepare'))
                    r=await client.post('/api/v1/jobs/run-daily-pipeline',json=body,headers={"authorization":"Bearer "+job_token});self.assertEqual(r.status_code,200,r.text)
                    self.assertEqual(r.json()['wearable_patients_synced'],1)
                    with mock_patch('patient_access.now', return_value=history_day):
                        history = await client.post('/api/v1/patient/import-history', json={})
                        self.assertEqual(history.json()['status'], 'complete')
                        self.assertEqual(history.json()['imported_days'], 1)
                    self.assertEqual(r.json()['deliveries_queued'],0)
                    r=await client.post('/api/v1/jobs/run-daily-pipeline',json=body,headers={"authorization":"Bearer "+job_token});self.assertTrue(r.json()['repeated'])
                    # A configured production auth mode rejects anonymous clinic access.
                    with patch.dict(os.environ,{"WINSLOW_AUTH_MODE":"cognito"}):
                        self.assertEqual((await client.get('/api/v1/operations')).status_code,401)
                    self.assertEqual((await client.post('/api/v1/patient/revoke',json={})).status_code,200)
                    self.assertEqual((await client.get('/api/v1/patient/session')).status_code,401)
                    self.assertEqual((await client.post('/api/v1/webhooks/open-wearables',content=raw,headers=signed('revoked-'+patient_id))).status_code,410)
                    r=await client.get('/api/v1/operations');self.assertEqual(r.status_code,200,r.text)
                    self.assertNotIn('fixture-key',r.text)
                    self.assertIn('Sharing stopped', [x['status'] for x in r.json()['connections']])
                # No real messages: mock transport accepts the encrypted test outbox request.
                from delivery import enqueue
                key=Fernet.generate_key().decode()
                with patch.dict(os.environ,{"WINSLOW_AUTH_MODE":"cognito","WINSLOW_DELIVERY_ENABLED":"true","WINSLOW_DELIVERY_KEY":key,"TELNYX_API_KEY":"fixture-key","TELNYX_FROM":"+15555550112"}):
                    async with SessionLocal.begin() as db:
                        did=await enqueue(db,'test-'+patient_id,'sms','+15555550111','Update','Sign in to review your workspace.')
                        await enqueue(db,'test-'+patient_id,'sms','+15555550111','Update','Sign in to review your workspace.')
                    result=await dispatch();self.assertEqual(result['accepted'],1)
                    async with SessionLocal() as db:
                        row=await db.get(DeliveryOutbox,did)
                        self.assertNotIn('15555',row.encrypted_payload);self.assertEqual(row.attempts,1)
                    self.assertEqual((await dispatch())['accepted'],0)
        finally:
            async with SessionLocal.begin() as db:
                await db.execute(delete(Patient).where(Patient.id==patient_id))
                await db.execute(delete(WearableReceipt).where(WearableReceipt.id.like('%'+patient_id)))
                await db.execute(delete(DeliveryOutbox).where(DeliveryOutbox.provider_id=='synthetic-message'))
            await engine.dispose()
