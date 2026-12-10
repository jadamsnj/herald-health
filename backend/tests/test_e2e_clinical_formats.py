"""Standard formats in: HL7 v2 ORU, FHIR R4 Bundle and C-CDA all land through the same import checks
(MRN only, ranges, duplicates, preview), unknown codes are reported, and unsafe XML is refused."""
import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select

from main import app
from models import AssessmentAssignment, Base, LabResult, Patient, PatientExternalId, SessionLocal, SpotObservation, engine

CLINIC = "clinic_formats_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
DAY = (datetime.now(ZONE) - timedelta(days=20)).strftime("%Y%m%d")
ISO = f"{DAY[:4]}-{DAY[4:6]}-{DAY[6:]}"

HL7 = "\r".join([
    f"MSH|^~\\&|LAB|QUEST|HERALD|CLINIC|{DAY}0830||ORU^R01|MSG001|P|2.5.1",
    "PID|1||H700^^^CLINIC^MR~999-00-1111^^^SSA^SS||GARCIA^MARIA^L||19580304|F|||||||SPA",
    f"OBR|1||ORD1|24331-1^Lipid panel^LN|||{DAY}0715",
    "OBX|1|NM|13457-7^LDL Chol Calc^LN||131|mg/dL|0-99|H|||F",
    "OBX|2|NM|2093-3^Cholesterol, Total^LN||221|mg/dL|100-199|H|||F",
    "OBX|3|NM|718-7^Hemoglobin^LN||13.1|g/dL|11.5-15.5|N|||F",
    "OBX|4|NM|4548-4^Hemoglobin A1c^LN||6.1|%|4.8-5.6|H|||P",
    f"OBR|2||ORD2|44249-1^PHQ-9 panel^LN|||{DAY}0900",
    "OBX|1|NM|44261-6^PHQ-9 total score^LN||12|{score}|||||F",
]).encode()

FHIR = {"resourceType": "Bundle", "type": "collection", "entry": [
    {"resource": {"resourceType": "Patient", "id": "p1", "birthDate": "1949-07-01",
                  "identifier": [{"type": {"coding": [{"code": "MR"}]}, "value": "F800"}],
                  "name": [{"given": ["Walter"], "family": "Ng"}]}},
    {"resource": {"resourceType": "Observation", "status": "final", "subject": {"reference": "Patient/p1"},
                  "effectiveDateTime": f"{ISO}T09:00:00Z", "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9"}]},
                  "component": [
                      {"code": {"coding": [{"system": "http://loinc.org", "code": "8480-6"}]}, "valueQuantity": {"value": 152, "unit": "mmHg"}},
                      {"code": {"coding": [{"system": "http://loinc.org", "code": "8462-4"}]}, "valueQuantity": {"value": 94, "unit": "mmHg"}}]}},
    {"resource": {"resourceType": "Observation", "status": "final", "subject": {"reference": "Patient/p1"},
                  "effectiveDateTime": f"{ISO}T09:00:00Z", "code": {"coding": [{"system": "http://loinc.org", "code": "29463-7"}]},
                  "valueQuantity": {"value": 80, "code": "kg"}}},
    {"resource": {"resourceType": "Observation", "status": "final", "subject": {"reference": "Patient/p1"},
                  "effectiveDateTime": ISO, "code": {"coding": [{"system": "http://loinc.org", "code": "33914-3"}]},
                  "valueQuantity": {"value": 48}}},
]}

CCDA = f"""<?xml version="1.0"?>
<ClinicalDocument xmlns="urn:hl7-org:v3">
  <recordTarget><patientRole>
    <id root="2.16.840.1.113883.4.1" extension="111-22-3333"/>
    <id root="1.2.3.4" extension="C900"/>
    <patient><name><given>June</given><family>Park</family></name><birthTime value="19700115"/></patient>
  </patientRole></recordTarget>
  <component><structuredBody>
    <component><section><code code="8716-3"/>
      <entry><organizer><component><observation><code code="8480-6" codeSystem="2.16.840.1.113883.6.1"/><statusCode code="completed"/>
        <effectiveTime value="{DAY}"/><value value="138" unit="mm[Hg]"/></observation></component>
      <component><observation><code code="8462-4" codeSystem="2.16.840.1.113883.6.1"/><statusCode code="completed"/>
        <effectiveTime value="{DAY}"/><value value="86" unit="mm[Hg]"/></observation></component></organizer></entry>
    </section></component>
    <component><section><code code="30954-2"/>
      <entry><observation><code code="9318-7" codeSystem="2.16.840.1.113883.6.1"/><statusCode code="completed"/>
        <effectiveTime value="{DAY}"/><value value="42" unit="mg/g"/></observation></entry>
    </section></component>
  </structuredBody></component>
</ClinicalDocument>""".encode()


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class ClinicalFormatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a", "WINSLOW_DEMO_ROLE": "admin",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AssessmentAssignment, LabResult, SpotObservation, PatientExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def send(self, name, raw, preview=False):
        r = await self.client.post("/api/v1/admin/import/patients", files={"file": (name, raw, "application/octet-stream")},
                                   data={"preview": str(preview).lower(), "default_group": "enrolled"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    async def patient(self, mrn):
        async with SessionLocal() as db:
            ext = await db.scalar(select(PatientExternalId).where(PatientExternalId.clinic_id == CLINIC, PatientExternalId.value == mrn))
            return await db.get(Patient, ext.patient_id)

    async def test_hl7_oru(self):
        r = await self.send("result.hl7", HL7)
        self.assertEqual((r["format"], r["patients_new"], r["labs"]), ("hl7v2", 1, 2))
        self.assertTrue(any("718-7" in n for n in r["notes"]))  # hemoglobin: not a tracked marker
        self.assertTrue(any("not final" in n for n in r["notes"]))        # preliminary A1c held back
        self.assertEqual(r["assessments"], 1)
        p = await self.patient("H700")                                    # MR identifier, not the SSN
        async with SessionLocal() as db:
            phq = await db.scalar(select(AssessmentAssignment).where(AssessmentAssignment.patient_id == p.id))
            self.assertEqual((phq.form_key, phq.score, phq.source), ("phq9", 12, "imported"))
        self.assertEqual((p.full_name, p.preferred_language), ("Maria Garcia", "es"))
        again = await self.send("result.hl7", HL7)
        self.assertEqual((again["labs"], again["assessments"]), (0, 0))

    async def test_fhir_bundle(self):
        r = await self.send("bundle.json", json.dumps(FHIR).encode())
        self.assertEqual((r["format"], r["patients_new"], r["office_bp"], r["weight"], r["labs"]), ("fhir", 1, 1, 1, 1))
        p = await self.patient("F800")
        async with SessionLocal() as db:
            obs = {o.observation["kind"]: o.observation for o in (await db.scalars(select(SpotObservation).where(SpotObservation.patient_id == p.id))).all()}
        self.assertEqual((obs["office_blood_pressure"]["systolic"], obs["weight"]["weight"]), (152, 176.4))

    async def test_ccda_and_unsafe_xml(self):
        r = await self.send("summary.xml", CCDA, preview=True)
        self.assertEqual((r["format"], r["patients_new"], r["office_bp"], r["labs"]), ("ccda", 1, 1, 1))
        await self.send("summary.xml", CCDA)
        self.assertEqual((await self.patient("C900")).full_name, "June Park")
        bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ClinicalDocument xmlns="urn:hl7-org:v3">&a;</ClinicalDocument>'
        r = await self.client.post("/api/v1/admin/import/patients", files={"file": ("x.xml", bomb, "text/xml")})
        self.assertEqual(r.status_code, 422)
