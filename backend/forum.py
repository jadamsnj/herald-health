"""Herald Commons: a forum where clinics share studies, protocols and how they run the program.

Each clinic runs in its own network, so the forum lives on one Herald-run hub. A clinic's server calls the hub
with its clinic key (FORUM_HUB_URL + FORUM_CLINIC_KEY) and passes who is posting; staff never talk to the hub
directly. With no hub configured (demo, tests, or the hub itself), the same code runs against the local
database.

No patient details leave a clinic: posts and comments are screened for identifiers (emails, phone numbers,
SSNs, dates, MRNs, long id numbers) and refused with the reason, the author confirms there are none, a shared
protocol carries only the clinic's rules, and a shared study carries only aggregate numbers with any group
under 11 patients suppressed. Three reports hold a post until the Herald team reviews it."""
import hashlib
import hmac
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import ClinicProfile, ForumComment, ForumPost, ForumVote, get_db
from workspace_auth import require_operator

router = APIRouter(tags=["Herald Commons"])
COMMUNITIES = {
    "protocols": "Protocols: BP treatment steps, titration, follow-up timing",
    "studies": "Studies and results: what clinics measured and found",
    "workflows": "Workflows: worklists, staffing, onboarding, devices",
    "engagement": "Patient engagement: getting people measuring and staying with it",
    "questions": "Questions for other clinics",
}
MIN_CELL = 11  # suppress any shared count or rate built on fewer patients (small-cell rule)
HOLD_AT_REPORTS = 3
PHI_PATTERNS = [
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("a phone number", re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")),
    ("a Social Security number", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("a full date (use month and year at most)", re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b")),
    ("a medical record number", re.compile(r"\b(?:MRN|medical record)\s*(?:#|no\.?|number)?\s*:?\s*[A-Z0-9-]{3,}", re.I)),
    ("a long id number", re.compile(r"(?<![\d.])\d{7,}(?![\d.])")),
    ("a date of birth", re.compile(r"\b(?:DOB|date of birth|born on)\b", re.I)),
]


def _now():
    return datetime.now(timezone.utc)


def phi_findings(*texts: str):
    found = []
    for text in texts:
        for label, pattern in PHI_PATTERNS:
            if pattern.search(text or "") and label not in found:
                found.append(label)
    return found


def _screen(*texts):
    found = phi_findings(*texts)
    if found:
        raise HTTPException(422, "Remove patient details before sharing: this looks like it includes " + ", ".join(found) + ".")


# ---------- hub logic (runs on the hub, or locally when there is no hub) ----------

def _hot(score: int, created: datetime) -> float:
    hours = (_now() - created).total_seconds() / 3600
    return math.copysign(math.log10(max(abs(score), 1)), score) - hours / 45


def _post(p: ForumPost, mine: Dict[str, int], viewer_clinic: str, full=False):
    out = {"id": p.id, "community": p.community, "kind": p.kind, "title": p.title, "clinic_name": p.clinic_name,
           "author_name": p.author_name, "created_at": p.created_at.isoformat(), "score": p.score, "comments": p.comment_count,
           "my_vote": mine.get(p.id, 0), "own_clinic": p.clinic_id == viewer_clinic, "status": p.status,
           "excerpt": p.body[:280]}
    if full:
        out["body"], out["attachment"] = p.body, p.attachment
    return out


async def hub_list(db, who, community: Optional[str], sort: str, q: Optional[str]):
    query = select(ForumPost).where(ForumPost.status == "visible")
    if community:
        query = query.where(ForumPost.community == community)
    if q:
        like = f"%{q[:80]}%"
        query = query.where(or_(ForumPost.title.ilike(like), ForumPost.body.ilike(like)))
    rows = (await db.scalars(query.order_by(ForumPost.created_at.desc()).limit(300))).all()
    if sort == "top":
        rows = sorted(rows, key=lambda p: (-p.score, p.created_at), reverse=False)
    elif sort == "hot":
        rows = sorted(rows, key=lambda p: _hot(p.score, p.created_at), reverse=True)
    rows = rows[:100]
    mine = await _my_votes(db, who, [p.id for p in rows])
    return {"posts": [_post(p, mine, who["clinic_id"]) for p in rows], "communities": COMMUNITIES}


async def _my_votes(db, who, ids):
    voter = f"{who['clinic_id']}:{who['author_id']}"
    return dict((await db.execute(select(ForumVote.target_id, ForumVote.value).where(
        ForumVote.voter == voter, ForumVote.target_id.in_(ids or [""])))).all())


async def hub_get(db, who, post_id: str):
    p = await db.get(ForumPost, post_id)
    if not p or (p.status != "visible" and p.clinic_id != who["clinic_id"]):
        raise HTTPException(404, "Post not found.")
    comments = (await db.scalars(select(ForumComment).where(ForumComment.post_id == post_id, ForumComment.status == "visible")
                                 .order_by(ForumComment.created_at))).all()
    mine = await _my_votes(db, who, [p.id] + [c.id for c in comments])
    return {**_post(p, mine, who["clinic_id"], full=True),
            "comment_list": [{"id": c.id, "parent_id": c.parent_id, "body": c.body, "clinic_name": c.clinic_name,
                              "author_name": c.author_name, "created_at": c.created_at.isoformat(), "score": c.score,
                              "my_vote": mine.get(c.id, 0), "own_clinic": c.clinic_id == who["clinic_id"]} for c in comments]}


async def hub_create(db, who, body: Dict[str, Any]):
    if body.get("community") not in COMMUNITIES:
        raise HTTPException(422, "Choose a community.")
    attachment = body.get("attachment")
    _screen(body["title"], body["body"], json.dumps(attachment or {}))
    p = ForumPost(id=str(uuid.uuid4()), community=body["community"], kind=body.get("kind", "discussion"), title=body["title"],
                  body=body["body"], attachment=attachment, clinic_id=who["clinic_id"], clinic_name=who["clinic_name"],
                  author_id=who["author_id"], author_name=who["author_name"], created_at=_now(), score=1)
    db.add(p)
    db.add(ForumVote(target_id=p.id, voter=f"{who['clinic_id']}:{who['author_id']}", value=1))
    await db.flush()
    return _post(p, {p.id: 1}, who["clinic_id"], full=True)


async def hub_comment(db, who, post_id: str, body: Dict[str, Any]):
    p = await db.get(ForumPost, post_id, with_for_update=True)
    if not p or p.status != "visible":
        raise HTTPException(404, "Post not found.")
    _screen(body["body"])
    parent = body.get("parent_id")
    if parent and not await db.scalar(select(ForumComment.id).where(ForumComment.id == parent, ForumComment.post_id == post_id)):
        raise HTTPException(404, "The comment you're replying to is gone.")
    c = ForumComment(id=str(uuid.uuid4()), post_id=post_id, parent_id=parent, body=body["body"], clinic_id=who["clinic_id"],
                     clinic_name=who["clinic_name"], author_id=who["author_id"], author_name=who["author_name"], created_at=_now())
    db.add(c)
    p.comment_count += 1
    return {"id": c.id}


async def hub_vote(db, who, target_id: str, value: int):
    model = ForumPost if await db.get(ForumPost, target_id) else ForumComment
    target = await db.get(model, target_id, with_for_update=True)
    if not target:
        raise HTTPException(404, "Not found.")
    voter = f"{who['clinic_id']}:{who['author_id']}"
    vote = await db.get(ForumVote, (target_id, voter))
    old = vote.value if vote else 0
    if vote:
        vote.value = value
    else:
        db.add(ForumVote(target_id=target_id, voter=voter, value=value))
    target.score += value - old
    return {"score": target.score, "my_vote": value}


async def hub_report(db, who, target_id: str):
    model = ForumPost if await db.get(ForumPost, target_id) else ForumComment
    target = await db.get(model, target_id, with_for_update=True)
    if not target:
        raise HTTPException(404, "Not found.")
    voter = f"{who['clinic_id']}:{who['author_id']}"
    vote = await db.get(ForumVote, (target_id, voter))
    if vote and vote.reported:
        return {"reported": True}
    if vote:
        vote.reported = True
    else:
        db.add(ForumVote(target_id=target_id, voter=voter, value=0, reported=True))
    target.reports += 1
    if target.reports >= HOLD_AT_REPORTS:
        target.status = "held"
    return {"reported": True, "held": target.status == "held"}


async def hub_remove(db, who, target_id: str):
    for model in (ForumPost, ForumComment):
        target = await db.get(model, target_id, with_for_update=True)
        if target:
            if target.clinic_id != who["clinic_id"] or target.author_id != who["author_id"]:
                raise HTTPException(403, "Only the author can remove this.")
            target.status = "removed"
            return {"removed": True}
    raise HTTPException(404, "Not found.")


HUB = {"list": hub_list, "get": hub_get, "create": hub_create, "comment": hub_comment, "vote": hub_vote,
       "report": hub_report, "remove": hub_remove}


# ---------- hub HTTP surface (clinic servers call this with their clinic key) ----------

def _hub_keys() -> Dict[str, str]:
    """FORUM_HUB_CLINIC_KEYS: JSON {clinic_id: sha256 hex of that clinic's FORUM_CLINIC_KEY}."""
    try:
        return json.loads(os.getenv("FORUM_HUB_CLINIC_KEYS", "{}"))
    except json.JSONDecodeError:
        return {}


@router.post("/api/v1/forum-hub/{op}")
async def hub_endpoint(op: str, request: Request, db: AsyncSession = Depends(get_db)):
    if os.getenv("FORUM_ROLE") != "hub" or op not in HUB:
        raise HTTPException(404, "Not found.")
    payload = await request.json()
    who = payload.get("who") or {}
    expected = _hub_keys().get(who.get("clinic_id", ""))
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not expected or not key or not hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(), expected):
        raise HTTPException(401, "Unknown clinic or key.")
    return await HUB[op](db, who, *payload.get("args", []))


async def call_hub(db, who, op: str, *args):
    url = os.getenv("FORUM_HUB_URL", "").rstrip("/")
    if not url:
        return await HUB[op](db, who, *args)
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            reply = await client.post(f"{url}/api/v1/forum-hub/{op}", json={"who": who, "args": list(args)},
                                      headers={"Authorization": "Bearer " + os.getenv("FORUM_CLINIC_KEY", "")})
        except httpx.HTTPError as error:
            raise HTTPException(503, "Herald Commons is unreachable right now. Try again shortly.") from error
    if reply.status_code >= 400:
        detail = (reply.json() if reply.headers.get("content-type", "").startswith("application/json") else {}).get("detail")
        raise HTTPException(reply.status_code if reply.status_code < 500 else 503, detail or "Herald Commons refused the request.")
    return reply.json()


# ---------- clinic-side API (staff) ----------

async def _who(db, request) -> Dict[str, str]:
    staff = require_operator(request)
    profile = await db.get(ClinicProfile, staff["clinic_id"])
    return {"clinic_id": staff["clinic_id"], "clinic_name": profile.display_name if profile else staff["clinic_id"],
            "author_id": staff["clinician_id"], "author_name": staff.get("name") or staff["clinician_id"]}


@router.get("/api/v1/forum/posts")
async def list_posts(request: Request, community: Optional[str] = None, sort: Literal["hot", "new", "top"] = "hot",
                     q: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    return await call_hub(db, await _who(db, request), "list", community, sort, q)


@router.get("/api/v1/forum/posts/{post_id}")
async def get_post(post_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    return await call_hub(db, await _who(db, request), "get", post_id)


class PostIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    community: str
    title: str = Field(min_length=5, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    no_patient_details: bool
    share_protocol_id: Optional[str] = None
    share_study: bool = False


@router.post("/api/v1/forum/posts", status_code=201)
async def create_post(payload: PostIn, request: Request, db: AsyncSession = Depends(get_db)):
    if not payload.no_patient_details:
        raise HTTPException(422, "Confirm the post has no patient details.")
    who = await _who(db, request)
    _screen(payload.title, payload.body)  # screened here too, so nothing identifying leaves the clinic's network
    kind, attachment = "discussion", None
    if payload.share_protocol_id:
        from models import ClinicProtocol
        p = await db.get(ClinicProtocol, payload.share_protocol_id)
        if not p or p.clinic_id != who["clinic_id"]:
            raise HTTPException(404, "Protocol not found.")
        rules = {k: v for k, v in p.rules.items() if k != "document"}
        kind, attachment = "protocol", {"type": "protocol", "name": p.name, "version": p.version, "rules": rules}
    elif payload.share_study:
        kind, attachment = "study", {"type": "study", "metrics": await study_snapshot(db, request)}
    return await call_hub(db, who, "create", {"community": payload.community, "title": payload.title, "body": payload.body,
                                              "kind": kind, "attachment": attachment})


async def study_snapshot(db, request) -> Dict[str, Any]:
    """The clinic's study metrics as shared: rates and medians only, and nothing built on fewer than 11 patients."""
    from clinician_agent import study_metrics
    m = await study_metrics(request, db)
    ok = lambda n: n >= MIN_CELL
    s = m["sbp_change_90d"]
    return {
        "as_of": m["as_of"][:7], "patients": m["patients"] if ok(m["patients"]) else f"under {MIN_CELL}",
        "sbp_change_90d_median": s["median_mmhg"] if ok(s["n"]) else None, "sbp_change_90d_n": s["n"] if ok(s["n"]) else f"under {MIN_CELL}",
        "sbp_dropped_5_pct": round(100 * s["dropped_5_or_more"] / s["n"]) if ok(s["n"]) else None,
        "control_rate_pct": m["control_rate"]["pct"] if ok(m["control_rate"]["n"]) else None,
        "adherence_16_of_30_pct": m["adherence_16_of_30"]["pct"] if ok(m["adherence_16_of_30"]["n"]) else None,
        "followups_closed_7d_pct": m["followups_closed_7d"]["pct"] if ok(m["followups_closed_7d"]["n"]) else None,
        "days_to_treatment_decision_median": m["days_to_treatment_decision"]["median_days"] if ok(m["days_to_treatment_decision"]["n"]) else None,
        "staff_minutes_per_patient_month": m["staff_minutes_per_patient_month"]["value"] if ok(m["patients"]) else None,
        "suppressed_note": f"Numbers built on fewer than {MIN_CELL} patients are not shared.",
    }


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=5000)
    parent_id: Optional[str] = None


@router.post("/api/v1/forum/posts/{post_id}/comments", status_code=201)
async def comment(post_id: str, payload: CommentIn, request: Request, db: AsyncSession = Depends(get_db)):
    who = await _who(db, request)
    _screen(payload.body)
    return await call_hub(db, who, "comment", post_id, payload.model_dump())


class VoteIn(BaseModel):
    value: Literal[-1, 0, 1]


@router.post("/api/v1/forum/items/{item_id}/vote")
async def vote(item_id: str, payload: VoteIn, request: Request, db: AsyncSession = Depends(get_db)):
    return await call_hub(db, await _who(db, request), "vote", item_id, payload.value)


@router.post("/api/v1/forum/items/{item_id}/report")
async def report(item_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    return await call_hub(db, await _who(db, request), "report", item_id)


@router.post("/api/v1/forum/items/{item_id}/remove")
async def remove(item_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    return await call_hub(db, await _who(db, request), "remove", item_id)
