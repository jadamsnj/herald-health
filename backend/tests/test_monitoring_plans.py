"""Patient scope, immutable revisions and conflicting saves on disposable PostgreSQL."""
import asyncio
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import delete

from main import app
from models import Base, Patient, SessionLocal, engine


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class MonitoringPlanTests(unittest.IsolatedAsyncioTestCase):
    async def test_plan_lifecycle_and_isolation(self):
        self.assertIn("validation", engine.url.database)
        patients = [str(uuid4()), str(uuid4())]
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with SessionLocal.begin() as db:
            for patient, clinic in zip(patients, ("clinic_a", "clinic_b")):
                db.add(Patient(id=patient, clinic_id=clinic, full_name="Synthetic Runner", age=31,
                               phone_e164="+15555550100", assigned_clinician_id="reviewer"))
        path = "/api/v1/doctor/patients/" + patients[0] + "/monitoring-plan"
        foreign = path.replace(patients[0], patients[1])
        query = {"as_of": "2026-12-04"}
        edit = dict(expected_revision=0, cadence="daily", metrics=["steps"], effective_date="2026-12-04")
        try:
            with patch.dict(os.environ, WINSLOW_AUTH_MODE="demo", WINSLOW_CLINIC_ID="clinic_a",
                            WINSLOW_CLINICIAN_ID="reviewer"):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    self.assertEqual((await client.get(foreign, params=query)).status_code, 404)
                    self.assertEqual((await client.post(foreign, json=edit)).status_code, 404)
                    self.assertEqual((await client.post(path, json=dict(edit, owner_id="spoof"))).status_code, 422)
                    self.assertEqual((await client.post(path, json=dict(edit, metrics=[]))).status_code, 422)
                    results = await asyncio.gather(client.post(path, json=edit), client.post(path, json=edit))
                    self.assertEqual(sorted(r.status_code for r in results), [201, 409])
                    revised = dict(edit, expected_revision=1, effective_date="2026-12-05", cadence="weekly")
                    with patch.dict(os.environ, WINSLOW_CLINICIAN_ID="another"):
                        self.assertEqual((await client.post(path, json=revised)).status_code, 403)
                        self.assertEqual((await client.get(path, params=query)).status_code, 200)
                    self.assertEqual((await client.post(path, json=revised)).status_code, 201)
                    self.assertEqual((await client.post(path, json=dict(edit, expected_revision=2))).status_code, 422)
                    view = (await client.get(path, params=query)).json()
                    self.assertEqual(view["effective"]["revision"], 1)
                    self.assertEqual([(r["revision"], r["owner_id"], r["cadence"]) for r in view["history"]],
                                     [(2, "reviewer", "weekly"), (1, "reviewer", "daily")])
                    later = await client.get(path, params={"as_of": "2026-12-05"})
                    self.assertEqual(later.json()["effective"]["revision"], 2)
        finally:
            async with SessionLocal.begin() as db:
                await db.execute(delete(Patient).where(Patient.id.in_(patients)))
            await engine.dispose()
