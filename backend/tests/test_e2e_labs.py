"""Labs end to end: FHIR Observation pull from the EHR, PDF upload with draft extraction that staff must
confirm, manual entry, encrypted storage, and the patient's own view of confirmed results only."""
import hashlib
import os
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import delete, select

from labs import collected_date, detect_lab, extract_values, parse_range
from main import app
from models import Base, LabDocument, LabResult, Patient, PatientExternalId, PatientSession, SessionLocal, engine

CLINIC = "clinic_labs_validation"
ORIGIN = "https://clinic.example"
FHIR = "https://ehr.example/fhir/R4"


def make_pdf(lines):
    """A minimal one-page PDF with a text layer, built by hand so the tests need no PDF library."""
    ops = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    for line in lines:
        ops.append("(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


REPORT = ["Example Reference Laboratory", "Collected: 11/20/2026", "Test Result Units Reference Range",
          "Hemoglobin A1c 6.1 % <5.7", "Cholesterol, Total 212 mg/dL <200", "HDL Cholesterol 48 mg/dL >39",
          "LDL Cholesterol (calc) 131 mg/dL <100", "Triglycerides 165 mg/dL <150", "Creatinine 1.0 mg/dL 0.6-1.3",
          "eGFR 82 mL/min/1.73m2 >59", "Potassium 4.2 mmol/L 3.5-5.1"]


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class LabTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient, token = str(uuid4()), secrets.token_urlsafe(32)
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=CLINIC, full_name="Synthetic Labs", age=59,
                           phone_e164="+15555551001", assigned_clinician_id="dr_a"))
            await db.flush()
            db.add(PatientSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), patient_id=self.patient,
                                  expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_DOCUMENT_KEY": Fernet.generate_key().decode()}))
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))
        self.portal = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN},
            cookies={"winslow_patient": token}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (LabResult, LabDocument, PatientExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(PatientSession).where(PatientSession.patient_id == self.patient))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    def test_quest_and_labcorp_layouts(self):
        quest = "\n".join(["Quest Diagnostics Incorporated", "Collected: 11/20/2026 08:15 EST",
                           "HEMOGLOBIN A1c 6.1 H <5.7 % of total Hgb", "HDL CHOLESTEROL 48 > OR = 40 mg/dL",
                           "LDL-CHOLESTEROL 131 H <100 mg/dL (calc)", "UREA NITROGEN (BUN) 18 7-25 mg/dL",
                           "BUN/CREATININE RATIO 18 6-22", "EGFR 82 > OR = 60 mL/min/1.73m2",
                           "ALBUMIN/CREATININE RATIO, RANDOM URINE 45 H <30 mg/g creat"])
        labcorp = "\n".join(["Labcorp", "Date Collected: 11/21/2026",
                             "Test Current Result and Flag Previous Result and Date Units Reference Interval",
                             "Hemoglobin A1c 01 6.1 High 5.9 05/01/2026 % 4.8-5.6", "BUN/Creatinine Ratio 01 18 9-20",
                             "BUN 01 18 mg/dL 6-24", "Creatinine 01 1.02 0.98 05/01/2026 mg/dL 0.76-1.27",
                             "LDL Chol Calc (NIH) 01 131 High mg/dL 0-99", "HDL Cholesterol 01 48 mg/dL >39",
                             "TSH 01 2.150 uIU/mL 0.450-4.500"])
        q = {f["code"]: f for f in extract_values(quest)}
        self.assertEqual((detect_lab(quest), str(collected_date(quest))), ("Quest Diagnostics", "2026-11-20"))
        self.assertEqual((q["4548-4"]["value"], q["4548-4"]["report_flag"], q["4548-4"]["range"]), (6.1, "H", "<5.7"))
        self.assertEqual(parse_range(q["2085-9"]["range"]), (40, None))
        self.assertEqual((q["3094-0"]["value"], q["33914-3"]["range"], q["9318-7"]["value"]), (18, ">=60", 45))
        lc = {f["code"]: f for f in extract_values(labcorp)}
        self.assertEqual((detect_lab(labcorp), str(collected_date(labcorp))), ("Labcorp", "2026-11-21"))
        self.assertEqual((lc["4548-4"]["value"], lc["4548-4"]["range"], lc["4548-4"]["unit"]), (6.1, "4.8-5.6", "%"))
        self.assertEqual((lc["13457-7"]["value"], lc["13457-7"]["report_flag"]), (131, "H"))
        self.assertEqual((lc["2160-0"]["value"], lc["2160-0"]["range"]), (1.02, "0.76-1.27"))
        self.assertEqual((lc["3094-0"]["value"], lc["3016-3"]["value"], lc["3016-3"]["unit"]), (18, 2.15, "uIU/mL"))

    def test_extraction_rules(self):
        found = {f["code"]: f for f in extract_values("\n".join(REPORT))}
        self.assertEqual(found["4548-4"]["value"], 6.1)
        self.assertEqual(found["13457-7"]["value"], 131)
        self.assertEqual(found["2085-9"]["value"], 48)
        self.assertEqual(found["2093-3"]["value"], 212)
        self.assertEqual(parse_range("0.6-1.3"), (0.6, 1.3))
        self.assertEqual(parse_range("<200"), (None, 200))

    async def test_pdf_upload_drafts_then_confirm(self):
        bad = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/lab-documents",
                                    files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
        self.assertEqual(bad.status_code, 422)
        pdf = make_pdf(REPORT)
        up = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/lab-documents",
                                   files={"file": ("quest report.pdf", pdf, "application/pdf")})
        self.assertEqual(up.status_code, 201, up.text)
        body = up.json()
        self.assertEqual(body["collected_on"], "2026-11-20")
        drafts = {d["code"]: d for d in body["drafts"]}
        self.assertEqual(len(drafts), 8)
        self.assertEqual((drafts["4548-4"]["value"], drafts["4548-4"]["flag"]), (6.1, "H"))
        self.assertEqual(drafts["2085-9"]["flag"], "N")

        # Drafts are invisible to the patient and to the chart until confirmed.
        self.assertEqual((await self.portal.get("/api/v1/patient/my-labs")).json()["markers"], [])
        labs = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/labs")).json()
        self.assertEqual((len(labs["markers"]), len(labs["drafts"])), (0, 8))

        await self.staff.post(f"/api/v1/doctor/labs/{drafts['4548-4']['id']}/confirm", json={})
        fixed = await self.staff.post(f"/api/v1/doctor/labs/{drafts['13457-7']['id']}/confirm", json={"value": 113})
        self.assertEqual(fixed.json()["value"], 113)
        for code, d in drafts.items():
            if code not in ("4548-4", "13457-7"):
                await self.staff.delete(f"/api/v1/doctor/labs/{d['id']}")
        labs = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/labs")).json()
        self.assertEqual([m["code"] for m in labs["markers"]], ["4548-4", "13457-7"])
        self.assertEqual(labs["documents"][0]["status"], "reviewed")

        stored = await self.staff.get(f"/api/v1/doctor/lab-documents/{body['document_id']}/file")
        self.assertEqual(stored.content, pdf)
        async with SessionLocal.begin() as db:
            raw = await db.scalar(select(LabDocument.encrypted_content).where(LabDocument.id == body["document_id"]))
        self.assertNotIn(b"Hemoglobin", raw)

        mine = (await self.portal.get("/api/v1/patient/my-labs")).json()["markers"]
        self.assertEqual(mine[0]["plain_name"], "Average blood sugar (A1c)")

    async def test_manual_entry_and_ehr_pull(self):
        added = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/labs",
                                      json={"code": "4548-4", "value": 5.4, "collected_on": "2026-06-01"})
        self.assertEqual((added.status_code, added.json()["flag"]), (201, "N"))

        await self.staff.put(f"/api/v1/doctor/patients/{self.patient}/external-ids", json={"system": FHIR, "value": "ehr-77"})
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key_file = tempfile.NamedTemporaryFile(suffix=".pem", delete=False)
        key_file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        key_file.close()
        seen = {}

        def ehr(request: httpx.Request):
            if request.url.path.endswith("/token"):
                seen["scope"] = parse_qs(request.content.decode())["scope"][0]
                return httpx.Response(200, json={"access_token": "t"})
            seen["params"] = dict(request.url.params)
            obs = lambda oid, code, value, unit, when, low=None, high=None, interp=None: {"resource": {
                "resourceType": "Observation", "id": oid, "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": code}]},
                "valueQuantity": {"value": value, "unit": unit}, "effectiveDateTime": when,
                "referenceRange": [{**({"low": {"value": low}} if low is not None else {}), **({"high": {"value": high}} if high is not None else {})}],
                **({"interpretation": [{"coding": [{"code": interp}]}]} if interp else {})}}
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": [
                obs("o1", "4548-4", 6.4, "%", "2026-11-01T09:00:00Z", high=5.6, interp="H"),
                obs("o2", "9318-7", 45, "mg/g", "2026-11-01T09:00:00Z", high=30),
                {"resource": {"resourceType": "Observation", "id": "bad", "status": "entered-in-error"}}]})

        real = httpx.AsyncClient
        try:
            with patch.dict(os.environ, {"FHIR_BASE_URL": FHIR, "FHIR_TOKEN_URL": "https://ehr.example/token",
                                         "FHIR_CLIENT_ID": "herald", "FHIR_PRIVATE_KEY_PATH": key_file.name}), \
                 patch("labs.httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **kw, transport=httpx.MockTransport(ehr))):
                first = (await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/labs/sync")).json()
                again = (await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/labs/sync")).json()
        finally:
            os.unlink(key_file.name)
        self.assertEqual((first["results"], again["results"]), (2, 2))
        self.assertEqual((seen["params"]["patient"], seen["params"]["category"]), ("ehr-77", "laboratory"))
        self.assertIn("Observation.read", seen["scope"])
        labs = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/labs")).json()
        a1c = next(m for m in labs["markers"] if m["code"] == "4548-4")
        self.assertEqual([h["value"] for h in a1c["history"]], [5.4, 6.4])  # re-sync did not duplicate
        uacr = next(m for m in labs["markers"] if m["code"] == "9318-7")
        self.assertEqual(uacr["latest"]["flag"], "H")
