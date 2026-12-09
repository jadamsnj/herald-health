"""Herald Commons: posts, threaded comments, votes, sorting, search; patient details refused before they leave
the clinic; shared protocols carry only rules; shared studies suppress small groups; reports hold a post;
and the clinic-to-hub call with clinic keys."""
import hashlib
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import delete

from main import app
from models import Base, ClinicProtocol, ForumComment, ForumPost, ForumVote, SessionLocal, engine

CLINIC = "clinic_forum_validation"
ORIGIN = "https://clinic.example"


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class ForumTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.env = {"WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a", "WINSLOW_CLINICIAN_NAME": "Dr. A",
                    "WINSLOW_DEMO_ROLE": "admin", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York"}
        self.enterContext(patch.dict(os.environ, self.env))
        for k in ("FORUM_HUB_URL", "FORUM_ROLE"):
            os.environ.pop(k, None)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(ForumVote).where(ForumVote.voter.like("clinic_forum%")))
            await db.execute(delete(ForumComment).where(ForumComment.clinic_id.like("clinic_forum%")))
            await db.execute(delete(ForumPost).where(ForumPost.clinic_id.like("clinic_forum%")))
            await db.execute(delete(ClinicProtocol).where(ClinicProtocol.clinic_id == CLINIC))
        await engine.dispose()

    async def post(self, **kw):
        body = {"community": "workflows", "title": "How we run the 7 AM huddle", "body": "We sort by next step.", "no_patient_details": True, **kw}
        return await self.client.post("/api/v1/forum/posts", json=body)

    async def test_posts_comments_votes_and_screening(self):
        r = await self.post()
        self.assertEqual(r.status_code, 201, r.text)
        pid = r.json()["id"]
        for bad in ("Call her at 555-201-3344", "MRN: A12345 had a spike", "Seen on 3/14/2026", "SSN 123-45-6789"):
            self.assertEqual((await self.post(body=bad)).status_code, 422, bad)
        self.assertEqual((await self.post(no_patient_details=False)).status_code, 422)
        c = await self.client.post(f"/api/v1/forum/posts/{pid}/comments", json={"body": "Same here, it saves us 20 minutes."})
        await self.client.post(f"/api/v1/forum/posts/{pid}/comments", json={"body": "How many staff?", "parent_id": c.json()["id"]})
        with patch.dict(os.environ, {"WINSLOW_CLINIC_ID": "clinic_forum_b", "WINSLOW_CLINICIAN_ID": "rn_b"}):
            v = await self.client.post(f"/api/v1/forum/items/{pid}/vote", json={"value": 1})
            self.assertEqual(v.json()["score"], 2)
            v = await self.client.post(f"/api/v1/forum/items/{pid}/vote", json={"value": -1})
            self.assertEqual(v.json()["score"], 0)
            other = await self.client.get(f"/api/v1/forum/posts/{pid}")
            self.assertFalse(other.json()["own_clinic"])
            self.assertEqual(len(other.json()["comment_list"]), 2)
            self.assertEqual((await self.client.post(f"/api/v1/forum/items/{pid}/remove")).status_code, 403)
        found = (await self.client.get("/api/v1/forum/posts?q=huddle&sort=new")).json()["posts"]
        self.assertEqual([p["id"] for p in found], [pid])
        for n in range(3):
            with patch.dict(os.environ, {"WINSLOW_CLINIC_ID": f"clinic_forum_r{n}", "WINSLOW_CLINICIAN_ID": "x"}):
                await self.client.post(f"/api/v1/forum/items/{pid}/report")
        self.assertEqual((await self.client.get("/api/v1/forum/posts?q=huddle")).json()["posts"], [])
        self.assertEqual((await self.client.get(f"/api/v1/forum/posts/{pid}")).json()["status"], "held")  # author still sees it

    async def test_share_protocol_and_study(self):
        r = await self.client.post("/api/v1/admin/protocols", json={"name": "HTN v1", "steps": [
            {"id": "1", "when": "above_target_no_meds", "do": "Start first-line therapy.", "options": ["Thiazide"]}]})
        r = await self.post(community="protocols", title="Our HTN protocol", body="Steps we use.", share_protocol_id=r.json()["id"])
        att = r.json()["attachment"]
        self.assertEqual((r.json()["kind"], att["rules"]["steps"][0]["do"]), ("protocol", "Start first-line therapy."))
        s = await self.post(community="studies", title="Our first 90 days", body="Early numbers.", share_study=True)
        m = s.json()["attachment"]["metrics"]
        self.assertEqual(m["patients"], "under 11")       # tiny clinic: counts suppressed
        self.assertIsNone(m["control_rate_pct"])

    async def test_hub_mode_with_clinic_keys(self):
        key = "k" * 40
        hub_env = {"FORUM_ROLE": "hub", "FORUM_HUB_CLINIC_KEYS": json.dumps({CLINIC: hashlib.sha256(key.encode()).hexdigest()})}
        real = httpx.AsyncClient
        with patch.dict(os.environ, {**hub_env, "FORUM_HUB_URL": "https://commons.herald.example", "FORUM_CLINIC_KEY": key}), \
             patch("forum.httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **{**kw, "transport": httpx.ASGITransport(app=app)})):
            r = await self.post(title="Posted through the hub")
            self.assertEqual(r.status_code, 201, r.text)
        with patch.dict(os.environ, {**hub_env, "FORUM_HUB_URL": "https://commons.herald.example", "FORUM_CLINIC_KEY": "wrong" * 8}), \
             patch("forum.httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **{**kw, "transport": httpx.ASGITransport(app=app)})):
            self.assertEqual((await self.post(title="Should be refused")).status_code, 401)
        r = await self.client.post("/api/v1/forum-hub/list", json={"who": {"clinic_id": CLINIC}, "args": [None, "hot", None]})
        self.assertEqual(r.status_code, 404)  # this server isn't the hub
