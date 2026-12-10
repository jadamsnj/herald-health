"""Clinician agent end to end: the clinic's own protocol (versions, one active), thin data asks for readings,
missing medications asks to confirm them, above-goal patients get the clinic's step with citations marked
"supports" or "related", only a clinic admin approves (edits logged, message sent in the patient's language),
dismissals, treatment events clearing the worklist flag, and the study metrics."""
import os
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select

from main import app
from models import (AgentSuggestion, AssessmentAssignment, Base, CareTask, ClinicNote, ClinicProtocol, Patient, PortalMessage,
                    SessionLocal, SpotObservation, TreatmentEvent, engine)

CLINIC = "clinic_agent_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
PROTOCOL = {
    "name": "Hypertension protocol", "min_valid_days": 6, "recheck_days": 28,
    "steps": [
        {"id": "1", "when": "above_target_no_meds", "do": "Start first-line therapy per clinic formulary.",
         "options": ["Thiazide-type diuretic", "ACE inhibitor or ARB", "Calcium channel blocker"], "cites": ["aha2025-home-target"]},
        {"id": "2", "when": "above_target_on_meds", "do": "Titrate the current agent or add a second class.",
         "options": ["Increase current dose", "Add second class"], "draft": "visit_agenda"},
        {"id": "3", "when": "above_target_low_adherence", "do": "Address adherence and technique before any change.",
         "draft": "patient_message", "cites": ["aha-smbp-technique"]},
    ],
}


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class ClinicianAgentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        today = datetime.now(ZONE).date()
        self.ids = {k: str(uuid4()) for k in ("high", "thin", "unknown_meds", "on_meds")}
        async with SessionLocal.begin() as db:
            for key, pid in self.ids.items():
                db.add(Patient(id=pid, clinic_id=CLINIC, full_name=f"Ana {key}", age=58, phone_e164="+15555550000",
                               assigned_clinician_id="dr_a", tags=[], preferred_language="es" if key == "thin" else "en"))
            await db.flush()
            for back in range(30):
                day = today - timedelta(days=back)
                for key in ("high", "unknown_meds", "on_meds") + (("thin",) if back in (0, 3, 9) else ()):
                    s = 146 if back < 14 else 138
                    db.add(SpotObservation(id=uuid4().hex, clinic_id=CLINIC, patient_id=self.ids[key],
                                           measured_at=datetime.combine(day, time(7), ZONE), origin="test",
                                           observation={"kind": "blood_pressure", "systolic": s, "diastolic": 88}))
            now = datetime.now(timezone.utc)
            for key, meds in (("high", ""), ("on_meds", "lisinopril")):
                db.add(AssessmentAssignment(id=str(uuid4()), clinic_id=CLINIC, patient_id=self.ids[key], form_key="htn_intake",
                                            form_name="BP program intake", due_on=today, status="completed", assigned_by="dr_a",
                                            assigned_by_name="Dr. A", created_at=now, completed_at=now - timedelta(days=40),
                                            answers={"medicines": meds, "missed_doses": 0}, flags=[], source="portal"))
        self.env = {"WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
                    "WINSLOW_CLINICIAN_NAME": "Dr. A", "WINSLOW_DEMO_ROLE": "admin", "WINSLOW_PUBLIC_URL": ORIGIN,
                    "WINSLOW_TIMEZONE": "America/New_York"}
        self.enterContext(patch.dict(os.environ, self.env))
        os.environ.pop("BEDROCK_AGENT_MODEL_ID", None)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AgentSuggestion, AssessmentAssignment, CareTask, ClinicNote, ClinicProtocol, PortalMessage,
                          SpotObservation, TreatmentEvent):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def run_agent(self, key):
        r = await self.client.post(f"/api/v1/doctor/patients/{self.ids[key]}/agent/run")
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    async def activate(self, body=PROTOCOL):
        r = await self.client.post("/api/v1/admin/protocols", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        r = await self.client.post(f"/api/v1/admin/protocols/{r.json()['id']}/activate")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    async def test_no_protocol_then_versions(self):
        s = await self.run_agent("high")
        self.assertEqual(s["situation"], "above_target_no_meds")
        self.assertIn("No active clinic protocol", s["next_step"]["text"])
        self.assertIsNone(s["next_step"]["step_id"])
        bad = await self.client.post("/api/v1/admin/protocols", json={**PROTOCOL, "steps": [{**PROTOCOL["steps"][0], "cites": ["made-up"]}]})
        self.assertEqual(bad.status_code, 422)
        v1 = await self.activate()
        v2 = await self.activate({**PROTOCOL, "name": "Hypertension protocol 2027"})
        self.assertEqual((v1["version"], v2["version"]), (1, 2))
        listed = (await self.client.get("/api/v1/doctor/protocols")).json()["protocols"]
        self.assertEqual([p["status"] for p in listed], ["active", "retired"])
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            self.assertEqual((await self.client.post("/api/v1/admin/protocols", json=PROTOCOL)).status_code, 403)

    async def test_step_citations_and_admin_approval(self):
        await self.activate()
        s = await self.run_agent("high")
        self.assertEqual(s["situation"], "above_target_no_meds")
        self.assertIn("146/88", s["what_changed"])
        self.assertIn("up from 138/88", s["what_changed"])
        self.assertEqual(s["next_step"]["step_id"], "1")
        self.assertIn("ACE inhibitor or ARB", s["next_step"]["options"])
        kinds = {(c["kind"], c["strength"]) for c in s["citations"]}
        self.assertIn(("protocol", "supports"), kinds)
        self.assertIn(("guideline", "supports"), kinds)  # the clinic cited the target guideline
        self.assertIn(("reading", "supports"), kinds)
        self.assertEqual(s["generator"], "rules")
        self.assertEqual(s["draft_kind"], "clinic_note")
        roster = (await self.client.get("/api/v1/doctor/patients/roster")).json()["patients"]
        flag = {r["patient_id"]: r["needs_treatment_decision"] for r in roster}
        self.assertTrue(flag[self.ids["high"]])
        self.assertFalse(flag[self.ids["thin"]])

        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            r = await self.client.post(f"/api/v1/admin/agent/suggestions/{s['id']}/approve", json={"final_text": s["draft_text"]})
            self.assertEqual(r.status_code, 403)
        edited = s["draft_text"] + "\nDiscussed with patient."
        r = await self.client.post(f"/api/v1/admin/agent/suggestions/{s['id']}/approve", json={
            "final_text": edited, "treatment": {"kind": "med_start", "detail": "Started per protocol step 1"}})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["edited"])
        self.assertEqual(body["decided_by_name"], "Dr. A")
        self.assertIn("note_id", body["filed"])
        async with SessionLocal() as db:
            note = await db.get(ClinicNote, body["filed"]["note_id"])
            self.assertFalse(note.shared_with_patient)
        self.assertEqual((await self.client.post(f"/api/v1/admin/agent/suggestions/{s['id']}/approve",
                                                 json={"final_text": "again"})).status_code, 404)
        roster = (await self.client.get("/api/v1/doctor/patients/roster")).json()["patients"]
        self.assertFalse({r["patient_id"]: r["needs_treatment_decision"] for r in roster}[self.ids["high"]])

    async def test_thin_data_missing_meds_and_on_meds(self):
        await self.activate()
        thin = await self.run_agent("thin")
        self.assertEqual(thin["situation"], "thin_data")
        self.assertEqual(thin["draft_kind"], "patient_message")
        self.assertEqual(thin["language"], "es")
        self.assertIn("lecturas", thin["draft_text"])
        r = await self.client.post(f"/api/v1/admin/agent/suggestions/{thin['id']}/approve", json={"final_text": thin["draft_text"]})
        self.assertFalse(r.json()["edited"])
        async with SessionLocal() as db:
            msg = await db.get(PortalMessage, r.json()["filed"]["message_id"])
            self.assertTrue(msg.ai_drafted)
        unknown = await self.run_agent("unknown_meds")
        self.assertEqual(unknown["situation"], "missing_medications")
        self.assertEqual(unknown["draft_kind"], "visit_agenda")
        on = await self.run_agent("on_meds")
        self.assertEqual((on["situation"], on["next_step"]["step_id"], on["draft_kind"]), ("above_target_on_meds", "2", "visit_agenda"))
        r = await self.client.post(f"/api/v1/admin/agent/suggestions/{on['id']}/approve", json={"final_text": on["draft_text"]})
        async with SessionLocal() as db:
            task = await db.get(CareTask, r.json()["filed"]["task_id"])
            self.assertEqual(task.title, "Visit agenda item")
        # A second run supersedes the earlier pending suggestion.
        again = await self.run_agent("unknown_meds")
        pending = (await self.client.get("/api/v1/doctor/agent/suggestions")).json()["suggestions"]
        self.assertEqual([p["id"] for p in pending if p["patient_id"] == self.ids["unknown_meds"]], [again["id"]])
        r = await self.client.post(f"/api/v1/doctor/agent/suggestions/{again['id']}/dismiss", json={"reason": "Seen in clinic today"})
        self.assertEqual(r.json()["status"], "dismissed")

    async def test_treatment_events_and_study_metrics(self):
        r = await self.client.post(f"/api/v1/doctor/patients/{self.ids['unknown_meds']}/treatment-events",
                                   json={"kind": "med_list", "detail": "amlodipine 5 mg"})
        self.assertEqual(r.status_code, 201)
        future = (datetime.now(ZONE).date() + timedelta(days=2)).isoformat()
        r = await self.client.post(f"/api/v1/doctor/patients/{self.ids['unknown_meds']}/treatment-events",
                                   json={"kind": "med_change", "detail": "x", "on_date": future})
        self.assertEqual(r.status_code, 422)
        s = await self.run_agent("unknown_meds")
        self.assertEqual(s["situation"], "above_target_on_meds")
        m = (await self.client.get("/api/v1/doctor/study/metrics")).json()
        self.assertEqual(m["patients"], 4)
        self.assertEqual(m["sbp_change_90d"]["not_yet_90_days"], 4)  # 30 days of data: no 90-day result yet
        self.assertEqual(m["control_rate"]["n"], 3)                   # the thin patient has too few readings this week
        self.assertEqual(m["control_rate"]["pct"], 0)
        self.assertEqual((m["adherence_16_of_30"]["pct"], m["adherence_16_of_30"]["n"]), (100, 3))  # thin patient: under 30 days of data
        self.assertEqual(m["days_to_treatment_decision"]["still_open"], 1)

    async def test_bedrock_rewording_is_gated_and_grounded(self):
        await self.activate()
        calls = []

        class Client:
            def __init__(self, reply):
                self.reply = reply

            def converse(self, **request):
                calls.append(request)
                return self.reply

        blocked = {"stopReason": "guardrail_intervened", "output": {"message": {"content": [{"text": "x"}]}}}
        ok = {"stopReason": "end_turn", "output": {"message": {"content": [{"text": "Reworded note."}]}}}
        env = {"BEDROCK_AGENT_MODEL_ID": "test-model", "BEDROCK_GUARDRAIL_ID": "gr-1"}
        with patch.dict(os.environ, {**env, "WINSLOW_AUTH_MODE": "cognito_off"}), \
             patch("hipaa.phi_to_cloud_ai_allowed", return_value=False), patch("bedrock_agent._get_bedrock_client", return_value=Client(ok)):
            from clinician_agent import _reword_with_bedrock
            self.assertEqual(_reword_with_bedrock("draft", "{}")[1], "rules")  # no BAA, no Bedrock
        self.assertEqual(calls, [])
        with patch.dict(os.environ, env), patch("bedrock_agent._get_bedrock_client", return_value=Client(blocked)):
            s = await self.run_agent("high")
        self.assertEqual((s["generator"], s["grounding"]["result"]), ("rules", "blocked"))
        self.assertIn("Start first-line therapy", s["draft_text"])
        self.assertEqual(calls[0]["guardrailConfig"]["guardrailIdentifier"], "gr-1")
        self.assertIn("grounding_source", calls[0]["messages"][0]["content"][0]["guardContent"]["text"]["qualifiers"])
        with patch.dict(os.environ, env), patch("bedrock_agent._get_bedrock_client", return_value=Client(ok)):
            s = await self.run_agent("high")
        self.assertEqual((s["generator"], s["draft_text"], s["grounding"]["result"]), ("bedrock", "Reworded note.", "passed"))
