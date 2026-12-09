"""Bulk import end to end: CSV and Excel, MRN matching only, comparison patients kept out of the worklist,
office BP kept apart from home BP, labs flagged from reference ranges, preview saves nothing, re-import
adds nothing twice, and the enrolled vs comparison study."""
import io
import os
import unittest
from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from openpyxl import Workbook
from sqlalchemy import delete, select

from main import app
from models import Base, LabResult, Patient, PatientExternalId, SessionLocal, SpotObservation, engine

CLINIC = "clinic_import_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class DataImportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.enrolled = str(uuid4())
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.enrolled, clinic_id=CLINIC, full_name="Rosa Enrolled", age=61, phone_e164="+15555550000",
                           assigned_clinician_id="dr_a", tags=[]))
            await db.flush()
            db.add(PatientExternalId(clinic_id=CLINIC, system="mrn", value="E100", patient_id=self.enrolled))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a", "WINSLOW_DEMO_ROLE": "admin",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (LabResult, SpotObservation, PatientExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    def csv_file(self, today):
        d = lambda back: (today - timedelta(days=back)).strftime("%m/%d/%Y")
        lines = ["MRN,Patient Name,Age,Group,Visit Date,SBP,DBP,Weight,A1c,LDL",
                 f"C200,Luis Comparison,66,comparison,{d(200)},150,92,210,6.9,",
                 f"C200,,,,{d(10)},146,90,,,140",
                 f"E100,Someone Else,40,enrolled,{d(150)},148,90,,,",   # name ignored: matched by MRN
                 f"E100,,,,{d(5)},132,82,,,",
                 f"C300,,,comparison,{d(30)},140,88,,,",                # new MRN without name/age
                 f"C200,,,,{(today + timedelta(days=3)).isoformat()},140,80,,,",
                 f"C200,,,,{d(12)},80,90,,,"]
        return ("visits.csv", "\n".join(lines).encode(), "text/csv")

    async def post(self, f, preview):
        return await self.client.post("/api/v1/admin/import/patients", files={"file": f}, data={"preview": str(preview).lower()})

    async def test_csv_preview_import_and_reimport(self):
        today = datetime.now(ZONE).date()
        f = self.csv_file(today)
        p = (await self.post(f, True)).json()
        self.assertEqual((p["patients_new"], p["patients_matched"], p["office_bp"], p["labs"], p["weight"]), (1, 1, 4, 2, 1))
        self.assertEqual(sorted(s["row"] for s in p["skipped"]), [6, 7, 8])
        async with SessionLocal() as db:
            self.assertEqual(len((await db.scalars(select(SpotObservation).where(SpotObservation.clinic_id == CLINIC))).all()), 0)
        r = (await self.post(f, False)).json()
        self.assertEqual((r["patients_new"], r["office_bp"], r["labs"]), (1, 4, 2))
        again = (await self.post(f, False)).json()
        self.assertEqual((again["patients_new"], again["office_bp"], again["labs"]), (0, 0, 0))
        async with SessionLocal() as db:
            luis = await db.scalar(select(Patient).where(Patient.clinic_id == CLINIC, Patient.full_name == "Luis Comparison"))
            self.assertEqual((luis.enrollment, luis.is_active), ("comparison", False))
            rosa = await db.get(Patient, self.enrolled)
            self.assertEqual(rosa.full_name, "Rosa Enrolled")
            labs = {l.code: l.flag for l in (await db.scalars(select(LabResult).where(LabResult.patient_id == luis.id))).all()}
            self.assertEqual(labs, {"4548-4": "H", "13457-7": "H"})
        roster = (await self.client.get("/api/v1/doctor/patients/roster")).json()["patients"]
        self.assertEqual([x["patient_id"] for x in roster], [self.enrolled])
        self.assertIsNone(roster[0]["bp_avg_14d"])  # office readings never count as home BP
        chart = (await self.client.get(f"/api/v1/doctor/patients/{luis.id}/chart")).json()
        self.assertEqual(chart["patient"]["enrollment"], "comparison")
        self.assertEqual([o["systolic"] for o in chart["office_bp"]], [150, 146])
        listed = (await self.client.get("/api/v1/doctor/study/comparison/patients")).json()["patients"]
        self.assertEqual([x["name"] for x in listed], ["Luis Comparison"])

        cmp_ = (await self.client.get("/api/v1/doctor/study/comparison?months=3")).json()
        enrolled, comparison = cmp_["groups"]["enrolled"], cmp_["groups"]["comparison"]
        self.assertEqual((enrolled["systolic_change"]["median_mmhg"], enrolled["systolic_change"]["dropped_5_or_more"]), (-16, 1))
        self.assertEqual(comparison["systolic_change"]["median_mmhg"], -4)
        self.assertEqual(enrolled["under_goal_latest"]["pct"], 0)
        self.assertIn("not randomized", cmp_["note"])

    async def test_excel_and_rules(self):
        wb = Workbook(); ws = wb.active
        ws.append(["mrn", "name", "age", "date", "systolic", "diastolic", "egfr"])
        ws.append(["X1", "Ana Excel", 72, datetime.now(ZONE).replace(tzinfo=None) - timedelta(days=3), 128, 78, 55])
        buf = io.BytesIO(); wb.save(buf)
        r = await self.client.post("/api/v1/admin/import/patients", files={"file": ("export.xlsx", buf.getvalue(),
                                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                                   data={"preview": "false", "default_group": "enrolled"})
        body = r.json()
        self.assertEqual((body["patients_new"], body["office_bp"], body["labs"]), (1, 1, 1), body)
        async with SessionLocal() as db:
            ana = await db.scalar(select(Patient).where(Patient.clinic_id == CLINIC, Patient.full_name == "Ana Excel"))
            self.assertTrue(ana.is_active)
            egfr = await db.scalar(select(LabResult).where(LabResult.patient_id == ana.id))
            self.assertEqual(egfr.flag, "L")
        bad = await self.client.post("/api/v1/admin/import/patients", files={"file": ("x.csv", b"name,date\nA,2026-01-01", "text/csv")})
        self.assertEqual(bad.status_code, 422)
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            r = await self.client.post("/api/v1/admin/import/patients", files={"file": ("x.csv", b"mrn\nA", "text/csv")})
            self.assertEqual(r.status_code, 403)
