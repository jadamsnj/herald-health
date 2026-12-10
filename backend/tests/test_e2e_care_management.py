"""Care management end to end: roster with tags and metric columns, patient chart with period comparison,
view-as-patient, care tasks with a morning reminder, note templates, time log, and clinic alert rules
evaluated by the 06:30 prepare run."""
import os
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select

from care_management import evaluate_rules, notify_due_tasks
from main import app
from models import (AlertRule, Base, CareTask, ClinicianNotification, DailySummary, DigestSubscription, NoteTemplate,
                    Patient, RuleAlertEvent, SessionLocal, SpotObservation, TimeLogEntry, engine)

CLINIC = "clinic_care_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class CareManagementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.today = datetime.now(ZONE).date()
        self.drifting, self.steady = str(uuid4()), str(uuid4())
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.drifting, clinic_id=CLINIC, full_name="Synthetic Drifting", age=58,
                           phone_e164="+15555550801", assigned_clinician_id="dr_a", tags=["Hypertension"]))
            db.add(Patient(id=self.steady, clinic_id=CLINIC, full_name="Synthetic Steady", age=71,
                           phone_e164="+15555550802", assigned_clinician_id="dr_a", tags=[]))
            db.add(DigestSubscription(clinician_id="coord_1", clinic_id=CLINIC, channels=["web"],
                                      role="care_coordinator", updated_at=datetime.now(timezone.utc)))
            await db.flush()
            for back in range(40):
                day = self.today - timedelta(days=back)
                drop = back < 2  # HRV falls 30% on the last two days for the drifting patient
                for pid, hrv in ((self.drifting, 42 if drop else 60), (self.steady, 55)):
                    db.add(DailySummary(patient_id=pid, clinic_id=CLINIC, summary_date=day, provider="whoop",
                                        last_sync_utc=datetime.now(timezone.utc), rhr_bpm=58 + (back % 3),
                                        hrv_rmssd_ms=hrv, total_sleep_minutes=420, steps=6000))
                if back < 20:
                    at = datetime.combine(day, time(7, 30), ZONE)
                    db.add(SpotObservation(id=uuid4().hex, clinic_id=CLINIC, patient_id=self.drifting, measured_at=at,
                                           origin="test", observation={"kind": "blood_pressure",
                                                                       "systolic": 150 if back < 10 else 128,
                                                                       "diastolic": 92 if back < 10 else 80}))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_CLINICIAN_NAME": "Dr. A", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York",
            "WINSLOW_DEMO_ROLE": "admin"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (RuleAlertEvent, AlertRule, CareTask, NoteTemplate, TimeLogEntry, ClinicianNotification,
                          DigestSubscription, SpotObservation, DailySummary):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def test_roster_tags_chart_and_patient_view(self):
        roster = (await self.client.get("/api/v1/doctor/patients/roster")).json()
        rows = {r["patient_id"]: r for r in roster["patients"]}
        self.assertEqual(len(rows), 2)
        drifting = rows[self.drifting]
        self.assertEqual(drifting["bp_avg_14d"], {"systolic": 144, "diastolic": 89})
        self.assertEqual(drifting["hrv"], 42)
        self.assertEqual(rows[self.steady]["bp_avg_14d"], None)  # missing stays missing
        # Ranked preventive metrics and one next action per row; the row needing a visit comes first.
        self.assertEqual(roster["patients"][0]["patient_id"], self.drifting)
        self.assertEqual((drifting["bp_7d"]["systolic"], drifting["bp_at_target"], drifting["bp_trend"]), (150, False, "up"))
        self.assertEqual((drifting["reading_days_30"], drifting["days_since_reading"]), (20, 0))
        self.assertEqual(drifting["next_action"], "Book visit")
        self.assertEqual(drifting["steps_7d"], 6000)
        steady = rows[self.steady]
        self.assertEqual((steady["bp_7d"], steady["days_since_reading"], steady["next_action"]), (None, None, "Remind to measure"))

        tagged = await self.client.put(f"/api/v1/doctor/patients/{self.steady}/tags",
                                       json={"tags": [" Post-op ", "post-op", "Hypertension"]})
        self.assertEqual(tagged.json()["tags"], ["Post-op", "Hypertension"])
        only = (await self.client.get("/api/v1/doctor/patients/roster?tag=post-op")).json()["patients"]
        self.assertEqual([r["patient_id"] for r in only], [self.steady])
        tags = (await self.client.get("/api/v1/doctor/tags")).json()["tags"]
        self.assertIn({"tag": "Hypertension", "patients": 2}, tags)

        chart = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/chart?days=7")).json()
        systolic = chart["metrics"]["systolic"]
        self.assertEqual((systolic["average"], systolic["previous_average"], systolic["change_pct"]), (150, 137.4, 9.2))
        self.assertEqual(chart["metrics"]["hrv"]["latest"]["value"], 42)
        self.assertLess(chart["metrics"]["hrv"]["change_pct"], 0)
        self.assertEqual(len(chart["metrics"]["hrv"]["series"]), 7)
        self.assertEqual((await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/chart?days=5")).status_code, 422)

        view = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/patient-view")).json()
        self.assertEqual(view["patient_name"], "Synthetic Drifting")
        self.assertEqual(len(view["blood_pressure"]), 20)
        home = view["home"]
        self.assertEqual((home["week_average"], home["days_measured"], home["at_goal"]), ({"systolic": 150, "diastolic": 92}, 7, False))
        self.assertIn("above your goal", home["status"])
        self.assertIsNone(home["alert_notice"])
        self.assertEqual(chart["preventive"]["next_action"], "Book visit")
        self.assertEqual((await self.client.get(f"/api/v1/doctor/patients/{uuid4()}/chart")).status_code, 404)

        # Default goal 130/80; a clinician can set a personal goal (here 155/95), and clear it again.
        self.assertEqual(chart["preventive"]["bp_target"], {"systolic": 130, "diastolic": 80})
        half = await self.client.put(f"/api/v1/doctor/patients/{self.drifting}/bp-goal", json={"systolic": 140})
        self.assertEqual(half.status_code, 422)
        self.assertEqual((await self.client.put(f"/api/v1/doctor/patients/{self.drifting}/bp-goal",
                                                json={"systolic": 160, "diastolic": 95})).status_code, 422)
        goal = (await self.client.put(f"/api/v1/doctor/patients/{self.drifting}/bp-goal", json={"systolic": 150, "diastolic": 95})).json()
        self.assertTrue(goal["individual"])
        chart = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/chart")).json()
        self.assertEqual(chart["preventive"]["bp_target"], {"systolic": 150, "diastolic": 95})
        home = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/patient-view")).json()["home"]
        self.assertEqual(home["goal"], {"systolic": 150, "diastolic": 95})
        cleared = (await self.client.put(f"/api/v1/doctor/patients/{self.drifting}/bp-goal", json={})).json()
        self.assertEqual((cleared["goal"], cleared["individual"]), ({"systolic": 130, "diastolic": 80}, False))

    async def test_tasks_templates_and_time_log(self):
        made = await self.client.post("/api/v1/doctor/tasks", json={"title": "Call about home cuff", "patient_id": self.drifting})
        self.assertEqual(made.status_code, 201, made.text)
        await self.client.post("/api/v1/doctor/tasks", json={"title": "Overdue recheck", "patient_id": self.steady,
                                                              "due_on": (self.today - timedelta(days=2)).isoformat()})
        mine = (await self.client.get("/api/v1/doctor/tasks")).json()["tasks"]
        self.assertEqual(len(mine), 2)
        self.assertEqual(sorted(t["overdue"] for t in mine), [False, True])
        self.assertEqual({t["patient_name"] for t in mine}, {"Synthetic Drifting", "Synthetic Steady"})
        async with SessionLocal.begin() as db:
            self.assertEqual(await notify_due_tasks(db, CLINIC, self.today), 1)
            note = await db.scalar(select(ClinicianNotification).where(ClinicianNotification.clinic_id == CLINIC,
                                                                       ClinicianNotification.kind == "task_due"))
        self.assertEqual(note.title, "2 care tasks due today")
        self.assertNotIn("Synthetic", note.title + note.body)
        done = await self.client.post(f"/api/v1/doctor/tasks/{made.json()['id']}/complete")
        self.assertEqual(done.json()["status"], "done")
        self.assertEqual(len((await self.client.get("/api/v1/doctor/tasks")).json()["tasks"]), 1)

        template = await self.client.post("/api/v1/doctor/note-templates", json={
            "name": "BP coaching", "category": "Blood pressure", "title": "Home BP check-in",
            "body": "Reviewed your home readings with you today."})
        self.assertEqual(template.status_code, 201)
        listed = (await self.client.get("/api/v1/doctor/note-templates")).json()["templates"]
        self.assertEqual([t["name"] for t in listed], ["BP coaching"])

        logged = await self.client.post(f"/api/v1/doctor/patients/{self.drifting}/time-log",
                                        json={"minutes": 12, "activity": "call", "note": "Reviewed readings"})
        self.assertEqual(logged.status_code, 201, logged.text)
        bad = await self.client.post(f"/api/v1/doctor/patients/{self.drifting}/time-log", json={"minutes": 0})
        self.assertEqual(bad.status_code, 422)
        chart = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/chart")).json()
        self.assertEqual(chart["time_log"]["month_minutes"], 12)
        self.assertEqual(len(chart["tasks"]), 1)

    async def test_alert_rules_fire_once_and_show_in_history(self):
        library = (await self.client.get("/api/v1/doctor/alert-rules")).json()["library"]
        hrv_rule = next(r for r in library if r["metric"] == "hrv")
        made = await self.client.post("/api/v1/admin/alert-rules", json={**hrv_rule, "create_task": True})
        self.assertEqual(made.status_code, 201, made.text)
        sleep = await self.client.post("/api/v1/admin/alert-rules", json={
            "name": "Short sleep", "metric": "sleep_minutes", "kind": "below", "value": 360, "streak_days": 3})
        self.assertEqual(sleep.status_code, 201)
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            denied = await self.client.post("/api/v1/admin/alert-rules", json={**hrv_rule})
            self.assertEqual(denied.status_code, 403)

        async with SessionLocal.begin() as db:
            first = await evaluate_rules(db, CLINIC, self.today)
        async with SessionLocal.begin() as db:
            again = await evaluate_rules(db, CLINIC, self.today)
        self.assertEqual((first["rules"], first["fired"], again["fired"]), (2, 1, 0))

        alerts = (await self.client.get("/api/v1/doctor/rule-alerts")).json()["alerts"]
        self.assertEqual([(a["patient_id"], a["rule_name"]) for a in alerts], [(self.drifting, "HRV below baseline")])
        self.assertIn("below the 21-day baseline", alerts[0]["detail"])
        async with SessionLocal.begin() as db:
            notes = (await db.scalars(select(ClinicianNotification).where(
                ClinicianNotification.clinic_id == CLINIC, ClinicianNotification.kind == "metric_rule"))).all()
            tasks = (await db.scalars(select(CareTask).where(CareTask.clinic_id == CLINIC))).all()
        self.assertEqual([n.clinician_id for n in notes], ["coord_1"])
        self.assertEqual([t.patient_id for t in tasks], [self.drifting])

        chart = (await self.client.get(f"/api/v1/doctor/patients/{self.drifting}/chart")).json()
        self.assertEqual(chart["alert_history"][0]["type"], "rule")
        ack = await self.client.post(f"/api/v1/doctor/rule-alerts/{alerts[0]['id']}/acknowledge")
        self.assertEqual(ack.status_code, 200)
        self.assertEqual((await self.client.get("/api/v1/doctor/rule-alerts")).json()["alerts"], [])
