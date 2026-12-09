"""Staff management end to end: admins invite staff (Cognito AdminCreateUser + group, mocked), change roles
(group swap), set duty roles that drive alert routing, deactivate (Cognito disable + global sign-out, and
Herald refuses the live session at once), reactivate; plus the safety rails around the last admin."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import httpx
from sqlalchemy import delete

from main import app
from models import Base, DigestSubscription, SessionLocal, StaffMember, engine

CLINIC = "clinic_staff_validation"
ORIGIN = "https://clinic.example"


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class StaffTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        now = datetime.now(timezone.utc)
        async with SessionLocal.begin() as db:
            db.add(StaffMember(id="me", clinic_id=CLINIC, clinician_id="admin_me", name="Admin Me", email="me@clinic.example",
                               role="admin", status="active", invited_by="herald", invited_by_name="Herald", created_at=now,
                               updated_at=now))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "admin_me",
            "WINSLOW_CLINICIAN_NAME": "Admin Me", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_DEMO_ROLE": "admin"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (StaffMember, DigestSubscription):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
        await engine.dispose()

    async def test_local_invite_roles_and_rails(self):
        bad = await self.client.post("/api/v1/admin/staff", json={"name": "X", "email": "nope", "role": "clinician"})
        self.assertEqual(bad.status_code, 422)
        made = await self.client.post("/api/v1/admin/staff", json={
            "name": "Nurse Rivera", "email": "Rivera@Clinic.example", "role": "coordinator", "duty_role": "care_coordinator"})
        self.assertEqual(made.status_code, 201, made.text)
        rivera = made.json()
        self.assertEqual((rivera["email"], rivera["status"], rivera["duty_role"]), ("rivera@clinic.example", "active", "care_coordinator"))
        dup = await self.client.post("/api/v1/admin/staff", json={"name": "Again", "email": "rivera@clinic.example", "role": "clinician"})
        self.assertEqual(dup.status_code, 409)
        async with SessionLocal() as db:
            sub = await db.get(DigestSubscription, rivera["clinician_id"])
        self.assertEqual(sub.role, "care_coordinator")

        on_call = (await self.client.put(f"/api/v1/admin/staff/{rivera['id']}", json={"duty_role": "on_call"})).json()
        self.assertEqual(on_call["duty_role"], "on_call")
        # Rails: no self-demotion, no self-deactivation, always one admin.
        self.assertEqual((await self.client.put("/api/v1/admin/staff/me", json={"role": "clinician"})).status_code, 409)
        self.assertEqual((await self.client.post("/api/v1/admin/staff/me/deactivate")).status_code, 409)
        promoted = (await self.client.put(f"/api/v1/admin/staff/{rivera['id']}", json={"role": "admin"})).json()
        self.assertEqual(promoted["role_label"], "Admin")

        off = (await self.client.post(f"/api/v1/admin/staff/{rivera['id']}/deactivate")).json()
        self.assertEqual(off["status"], "deactivated")
        async with SessionLocal() as db:
            self.assertIsNone(await db.get(DigestSubscription, rivera["clinician_id"]))
        directory = (await self.client.get("/api/v1/doctor/staff")).json()["staff"]
        self.assertEqual([s["name"] for s in directory], ["Admin Me"])
        back = (await self.client.post(f"/api/v1/admin/staff/{rivera['id']}/reactivate")).json()
        self.assertEqual((back["status"], back["duty_role"]), ("active", "clinician"))

        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            self.assertEqual((await self.client.get("/api/v1/admin/staff")).status_code, 403)
            self.assertEqual((await self.client.get("/api/v1/doctor/staff")).status_code, 200)

    async def test_cognito_sync(self):
        cognito = MagicMock()
        cognito.admin_create_user.return_value = {"User": {"Attributes": [{"Name": "sub", "Value": "sub-123"}]}}
        with patch.dict(os.environ, {"COGNITO_USER_POOL_ID": "us-east-1_TEST"}), patch("staff.cognito_client", return_value=cognito):
            made = (await self.client.post("/api/v1/admin/staff", json={
                "name": "Dr. Lee", "email": "lee@clinic.example", "phone_e164": "+15555550123", "role": "clinician"})).json()
            self.assertEqual((made["clinician_id"], made["status"]), ("sub-123", "invited"))
            kwargs = cognito.admin_create_user.call_args.kwargs
            self.assertEqual(kwargs["UserPoolId"], "us-east-1_TEST")
            self.assertIn({"Name": "custom:clinic_id", "Value": CLINIC}, kwargs["UserAttributes"])
            cognito.admin_add_user_to_group.assert_called_with(UserPoolId="us-east-1_TEST", Username="lee@clinic.example",
                                                               GroupName="winslow-clinicians")
            await self.client.put(f"/api/v1/admin/staff/{made['id']}", json={"role": "coordinator"})
            cognito.admin_remove_user_from_group.assert_called_with(UserPoolId="us-east-1_TEST", Username="lee@clinic.example",
                                                                    GroupName="winslow-clinicians")
            await self.client.post(f"/api/v1/admin/staff/{made['id']}/resend-invite")
            self.assertEqual(cognito.admin_create_user.call_args.kwargs["MessageAction"], "RESEND")
            await self.client.post(f"/api/v1/admin/staff/{made['id']}/deactivate")
            cognito.admin_disable_user.assert_called_once()
            cognito.admin_user_global_sign_out.assert_called_once()

        # A deactivated person's live Cognito session is refused at once.
        from staff import is_deactivated
        self.assertTrue(await is_deactivated("sub-123"))
        with patch.dict(os.environ, {"WINSLOW_AUTH_MODE": "cognito"}), \
             patch("workspace_auth.validate_id_token", return_value={"clinic_id": CLINIC, "clinician_id": "sub-123",
                                                                    "name": "Dr. Lee", "role": "coordinator"}):
            refused = await self.client.get("/api/v1/doctor/staff", cookies={"winslow_staff": "token"})
        self.assertEqual(refused.status_code, 401)
        self.assertIn("turned off", refused.text)
