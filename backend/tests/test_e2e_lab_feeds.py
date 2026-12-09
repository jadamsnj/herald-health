"""Direct lab feeds: HL7 ORU over HTTPS with a per-feed token and HL7 ACKs, MRN matching (never by name),
resends filed once, preliminary results held back, corrections replacing, unmatched results waiting in the
lab inbox, the S3 drop poller, and the EHR pull skipping what a feed already delivered."""
import io
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import delete, select

from main import app
from models import Base, ClinicianNotification, LabFeed, LabFeedMessage, LabResult, Patient, PatientExternalId, SessionLocal, engine

CLINIC = "clinic_labfeed_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
DAY = (datetime.now(ZONE) - timedelta(days=2)).strftime("%Y%m%d")


def oru(control, pid_ids, a1c="6.4", status="F", flag="H"):
    return "\r".join([f"MSH|^~\\&|LAB|QUEST|HERALD|CLINIC|{DAY}1200||ORU^R01^ORU_R01|{control}|P|2.5.1",
                      f"PID|1||{pid_ids}||DOE^JANE||19600101|F",
                      f"OBR|1|ORD1|Q1|4548-4^Hemoglobin A1c^LN|||{DAY}0700",
                      f"OBX|1|NM|4548-4^Hemoglobin A1c^LN||{a1c}|%|4.8-5.6|{flag}|||{status}",
                      f"OBX|2|NM|2093-3^Cholesterol, Total^LN||188|mg/dL|<200|N|||{status}"])


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class LabFeedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.pid, self.other = str(uuid4()), str(uuid4())
        async with SessionLocal.begin() as db:
            for pid, name in ((self.pid, "Jane Doe"), (self.other, "Jane Doe")):  # same name on purpose
                db.add(Patient(id=pid, clinic_id=CLINIC, full_name=name, age=66, phone_e164="+15555550000", assigned_clinician_id="dr_a", tags=[]))
            await db.flush()
            db.add(PatientExternalId(clinic_id=CLINIC, system="mrn", value="M123", patient_id=self.pid))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a", "WINSLOW_DEMO_ROLE": "admin",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York", "WINSLOW_DOCUMENT_KEY": Fernet.generate_key().decode()}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (ClinicianNotification, LabFeedMessage, LabResult, PatientExternalId, LabFeed):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def feed(self, transport="https"):
        r = await self.client.post("/api/v1/admin/lab-feeds", json={"lab": "quest", "account_number": "12345", "transport": transport})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    async def send(self, feed, body, token=None):
        return await self.client.post(f"/api/v1/lab-feeds/{feed['id']}/messages", content=body.encode(),
                                      headers={"Authorization": f"Bearer {token or feed['token']}", "Content-Type": "x-application/hl7-v2+er7"})

    async def results(self, pid):
        async with SessionLocal() as db:
            return {r.code: r for r in (await db.scalars(select(LabResult).where(LabResult.patient_id == pid))).all()}

    async def test_https_feed_matching_resend_and_corrections(self):
        f = await self.feed()
        self.assertEqual((await self.send(f, oru("C1", "M123"), token="wrong")).status_code, 401)
        r = await self.send(f, oru("C1", "Q-778^^^QUEST~M123^^^CLINIC^MR"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("MSA|AA|C1", r.text)
        labs = await self.results(self.pid)
        self.assertEqual((labs["4548-4"].value, labs["4548-4"].flag, labs["4548-4"].source, labs["4548-4"].ref_high), (6.4, "H", "quest", 5.6))
        self.assertEqual(labs["2093-3"].ref_high, 200)
        self.assertEqual(await self.results(self.other), {})              # same name, never matched by name
        again = await self.send(f, oru("C1", "M123"))
        self.assertIn("MSA|AA|C1", again.text)
        self.assertEqual(len(await self.results(self.pid)), 2)
        await self.send(f, oru("C2", "M123", a1c="7.0", status="P"))      # preliminary: held back
        self.assertEqual((await self.results(self.pid))["4548-4"].value, 6.4)
        batch = "FHS|^~\\&\rBHS|^~\\&\r" + oru("C3", "M123", a1c="6.2") + "\r" + "MSH|^~\\&|LAB|QUEST|H|C|x||ADT^A08|C4|P|2.5.1\rBTS|2\rFTS|1"
        r = await self.send(f, batch)
        self.assertIn("MSA|AA|C3", r.text)
        self.assertIn("MSA|AR|C4", r.text)
        paused = await self.client.post(f"/api/v1/admin/lab-feeds/{f['id']}/pause")
        self.assertEqual(paused.json()["status"], "paused")
        self.assertEqual((await self.send(f, oru("C5", "M123"))).status_code, 409)

    async def test_unmatched_inbox_and_remembered_identifier(self):
        f = await self.feed()
        await self.send(f, oru("U1", "Q-999^^^QUEST"))
        inbox = (await self.client.get("/api/v1/doctor/lab-inbox")).json()["messages"]
        self.assertEqual(len(inbox), 1)
        async with SessionLocal() as db:
            notes = (await db.scalars(select(ClinicianNotification).where(ClinicianNotification.clinic_id == CLINIC))).all()
            self.assertTrue(notes and all("Doe" not in n.title + n.body for n in notes))
        self.assertEqual((inbox[0]["lab"], inbox[0]["abnormal"]), ("Quest Diagnostics", 1))
        bad = await self.client.post(f"/api/v1/doctor/lab-inbox/{inbox[0]['id']}/match", json={"patient_id": self.other, "remember_identifier": "NOPE"})
        self.assertEqual(bad.status_code, 422)
        r = await self.client.post(f"/api/v1/doctor/lab-inbox/{inbox[0]['id']}/match", json={"patient_id": self.other, "remember_identifier": "Q-999"})
        self.assertEqual(r.json()["filed"], 2)
        await self.send(f, oru("U2", "Q-999^^^QUEST", a1c="6.0"))           # now files itself
        self.assertEqual((await self.results(self.other))["4548-4"].value, 6.0)
        self.assertEqual((await self.client.get("/api/v1/doctor/lab-inbox")).json()["messages"], [])

    async def test_s3_poller_and_ehr_fallback(self):
        f = await self.feed("s3")
        self.assertIsNone(f["token"])
        store = {f"{f['s3_prefix']}/incoming/a.hl7": oru("S1", "M123").encode(), f"{f['s3_prefix']}/incoming/b.hl7": b"not hl7"}

        class FakeS3:
            def list_objects_v2(self, Bucket, Prefix, MaxKeys):
                return {"Contents": [{"Key": k, "Size": len(v)} for k, v in store.items() if k.startswith(Prefix)]}

            def get_object(self, Bucket, Key):
                return {"Body": io.BytesIO(store[Key])}

            def copy_object(self, Bucket, CopySource, Key, ServerSideEncryption):
                store[Key] = store[CopySource["Key"]]

            def delete_object(self, Bucket, Key):
                del store[Key]

        from lab_feeds import poll_s3
        with patch.dict(os.environ, {"LAB_FEED_BUCKET": "herald-lab-drop"}), patch("lab_feeds._s3", return_value=FakeS3()):
            counts = await poll_s3(CLINIC)
        self.assertEqual((counts["files"], counts["messages"], counts["failed"]), (2, 1, 1))
        self.assertEqual(sorted(k.split("/")[-2] for k in store), ["failed", "processed"])
        self.assertEqual(len(await self.results(self.pid)), 2)
        from labs import store_ehr_results
        when = datetime.strptime(DAY, "%Y%m%d").strftime("%Y-%m-%d") + "T08:00:00-05:00"
        bundle = {"entry": [{"resource": {"resourceType": "Observation", "id": "ehr-1", "status": "final", "effectiveDateTime": when,
                                          "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}]},
                                          "valueQuantity": {"value": 6.4, "unit": "%"}}},
                            {"resource": {"resourceType": "Observation", "id": "ehr-2", "status": "final", "effectiveDateTime": when,
                                          "code": {"coding": [{"system": "http://loinc.org", "code": "13457-7"}]},
                                          "valueQuantity": {"value": 99, "unit": "mg/dL"}}}]}
        async with SessionLocal.begin() as db:
            await store_ehr_results(db, CLINIC, self.pid, bundle)
        labs = await self.results(self.pid)
        self.assertEqual(labs["4548-4"].source, "quest")                  # not duplicated from the EHR
        self.assertEqual(labs["13457-7"].source, "ehr")                   # the EHR still fills gaps
