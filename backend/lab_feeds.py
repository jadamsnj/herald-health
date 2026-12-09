"""Direct lab results from Quest, Labcorp or another reference lab, as HL7 v2 ORU^R01, so staff don't re-key
or wait for the EHR. Two ways in, set per feed:
- https: the clinic's interface engine (or the lab's) posts messages to /api/v1/lab-feeds/{feed_id}/messages
  with the feed's bearer token and gets an HL7 ACK back.
- s3: the lab drops files by SFTP into AWS Transfer Family, which writes to S3; Herald polls the prefix every
  15 minutes and moves each file to processed/ or failed/.

Patients are matched by the identifiers in PID-2, PID-3 and PID-4 against the clinic's MRNs and EHR ids,
never by name. A message that matches no one, or more than one patient, waits in the lab inbox until staff
choose the patient. Results are stored as final lab results with the lab's reference range and flag. The
EHR lab pull stays on as the fallback and skips a result the feed already delivered."""
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from clinic_admin import require_admin
from labs import MARKERS
from models import LabFeed, LabFeedMessage, LabResult, Patient, PatientExternalId, SessionLocal, get_db
from preventive_metrics import _zone
from workspace_auth import clinic_id as configured_clinic, require_operator

router = APIRouter(tags=["Lab feeds"])
LAB_NAMES = {"quest": "Quest Diagnostics", "labcorp": "Labcorp", "other": "Reference lab"}
MAX_BYTES = 2 * 1024 * 1024


def _now():
    return datetime.now(timezone.utc)


def _cipher() -> Fernet:
    key = os.getenv("WINSLOW_DOCUMENT_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        return Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_DOCUMENT_KEY before receiving lab results.") from error


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- HL7 v2 ORU parsing ----------

def split_messages(text: str) -> List[str]:
    """One or more messages, possibly in an FHS/BHS batch, with \\r, \\n or \\r\\n segment ends."""
    segments = [s.strip() for s in text.replace("\r\n", "\r").replace("\n", "\r").split("\r") if s.strip()]
    messages, current = [], []
    for seg in segments:
        if seg[:3] in ("FHS", "BHS", "BTS", "FTS"):
            continue
        if seg.startswith("MSH") and current:
            messages.append("\r".join(current))
            current = []
        current.append(seg)
    if current:
        messages.append("\r".join(current))
    return [m for m in messages if m.startswith("MSH")]


def _ts(text: str) -> Optional[datetime]:
    digits = "".join(ch for ch in (text or "") if ch.isdigit())
    for size, fmt in ((12, "%Y%m%d%H%M"), (8, "%Y%m%d")):
        if len(digits) >= size:
            try:
                return datetime.strptime(digits[:size], fmt).replace(tzinfo=_zone())
            except ValueError:
                return None
    return None


def parse_oru(message: str) -> Dict[str, Any]:
    segs = message.split("\r")
    msh = segs[0]
    fs = msh[3]
    comp = msh[4] if len(msh) > 4 else "^"
    m = msh.split(fs)
    get = lambda f, i: f[i] if len(f) > i else ""
    out = {"control_id": get(m, 9)[:64], "type": get(m, 8), "sending_app": get(m, 2), "sending_facility": get(m, 3),
           "ids": [], "results": [], "collected_at": None}
    if not out["control_id"]:
        raise ValueError("MSH-10 (message control id) is empty")
    obr_time, panel = None, ""
    for seg in segs[1:]:
        f = seg.split(fs)
        if f[0] == "PID":
            for idx in (2, 3, 4):
                for rep in get(f, idx).split("~"):
                    value = rep.split(comp)[0].strip()
                    if value:
                        out["ids"].append(value)
            out["birth"] = get(f, 7)[:8]
        elif f[0] == "OBR":
            obr_time = _ts(get(f, 7))
            panel = (get(f, 4).split(comp) + ["", ""])[1]
            out["collected_at"] = out["collected_at"] or obr_time
        elif f[0] == "OBX":
            ident = get(f, 3).split(comp) + ["", "", "", "", "", ""]
            code, name = ident[0].strip(), ident[1].strip()
            if ident[2] not in ("LN", "LOINC", "") and ident[5] in ("LN", "LOINC"):
                code, name = ident[3].strip(), ident[4].strip() or name
            raw = get(f, 5).strip()
            try:
                value = float(raw.lstrip("<>= "))
            except ValueError:
                value = None
            ref = get(f, 7).strip()
            low = high = None
            if "-" in ref:
                a, _, b = ref.partition("-")
                try:
                    low, high = float(a), float(b)
                except ValueError:
                    pass
            elif ref.startswith("<"):
                try:
                    high = float(ref.lstrip("<= "))
                except ValueError:
                    pass
            elif ref.startswith(">"):
                try:
                    low = float(ref.lstrip(">= "))
                except ValueError:
                    pass
            out["results"].append({"code": code, "name": name or code, "panel": panel, "value": value, "value_text": raw[:120],
                                   "unit": get(f, 6).split(comp)[0][:40], "ref_text": ref[:80], "ref_low": low, "ref_high": high,
                                   "flag": (get(f, 8).split(comp)[0] or "")[:8], "status": get(f, 11) or "F",
                                   "observed_at": _ts(get(f, 14)) or obr_time, "set_id": get(f, 1)})
    return out


def ack(parsed_or_msh: Dict[str, Any], code: str, text: str = "") -> str:
    stamp = datetime.now(_zone()).strftime("%Y%m%d%H%M%S")
    return "\r".join([f"MSH|^~\\&|HERALD|{configured_clinic()}|{parsed_or_msh.get('sending_app', '')}|"
                      f"{parsed_or_msh.get('sending_facility', '')}|{stamp}||ACK^R01|{uuid.uuid4().hex[:20]}|P|2.5.1",
                      f"MSA|{code}|{parsed_or_msh.get('control_id', '')}|{text[:80]}"]) + "\r"


# ---------- filing ----------

async def match_patient(db, clinic: str, ids: List[str]) -> List[str]:
    if not ids:
        return []
    found = set((await db.scalars(select(PatientExternalId.patient_id).where(
        PatientExternalId.clinic_id == clinic, PatientExternalId.value.in_(ids)))).all())
    found |= set((await db.scalars(select(Patient.id).where(Patient.clinic_id == clinic, Patient.id.in_(ids)))).all())
    return sorted(found)


async def file_results(db, feed: LabFeed, msg: LabFeedMessage, parsed: Dict[str, Any], patient_id: str) -> int:
    stored = 0
    for r in parsed["results"]:
        if r["status"] not in ("F", "C") or not r["code"]:
            continue  # preliminary results wait for the final message
        marker = MARKERS.get(r["code"], {})
        observed = r["observed_at"] or parsed["collected_at"] or msg.received_at
        values = {"id": str(uuid.uuid4()), "clinic_id": feed.clinic_id, "patient_id": patient_id, "code": r["code"][:40],
                  "name": (marker.get("name") or r["name"])[:120], "value": r["value"],
                  "value_text": None if r["value"] is not None else r["value_text"], "unit": r["unit"] or marker.get("unit"),
                  "ref_low": r["ref_low"], "ref_high": r["ref_high"], "ref_text": r["ref_text"] or None,
                  "flag": {"HH": "H", "LL": "L", "AA": "A", ">": "H", "<": "L"}.get(r["flag"], r["flag"] or "N")[:8],
                  "collected_at": observed, "source": feed.lab[:12], "status": "final", "created_at": _now(),
                  "source_ref": f"{feed.id[:8]}:{msg.control_id}:{r['set_id'] or r['code']}"[:120]}
        stmt = insert(LabResult).values(**values)
        # A corrected result (OBX-11 = C) replaces the earlier one from the same message line.
        await db.execute(stmt.on_conflict_do_update(constraint="uq_lab_source_ref", set_={
            k: stmt.excluded[k] for k in ("value", "value_text", "unit", "ref_low", "ref_high", "ref_text", "flag", "collected_at")}))
        stored += 1
    return stored


async def receive(db, feed: LabFeed, text: str) -> List[Dict[str, Any]]:
    """Files every message in the payload. Returns one outcome per message (for ACKs and the S3 poller)."""
    outcomes, cipher = [], _cipher()
    for message in split_messages(text):
        try:
            parsed = parse_oru(message)
        except (ValueError, IndexError) as error:
            outcomes.append({"control_id": "", "code": "AR", "error": str(error)[:200], "parsed": {}})
            continue
        if not parsed["type"].startswith("ORU"):
            outcomes.append({"control_id": parsed["control_id"], "code": "AR", "error": f"Only ORU^R01 is accepted, not {parsed['type']}", "parsed": parsed})
            continue
        existing = await db.scalar(select(LabFeedMessage).where(LabFeedMessage.feed_id == feed.id,
                                                                LabFeedMessage.control_id == parsed["control_id"]))
        if existing:  # resend of a message we already have: acknowledge, file nothing twice
            outcomes.append({"control_id": parsed["control_id"], "code": "AA", "status": "duplicate", "parsed": parsed})
            continue
        matches = await match_patient(db, feed.clinic_id, parsed["ids"])
        tests = [r["name"] for r in parsed["results"]]
        msg = LabFeedMessage(id=str(uuid.uuid4()), clinic_id=feed.clinic_id, feed_id=feed.id, control_id=parsed["control_id"],
                             received_at=_now(), status="unmatched", content=cipher.encrypt(message.encode()).decode(),
                             summary={"lab": LAB_NAMES.get(feed.lab, feed.label), "tests": tests[:30],
                                      "abnormal": sum(1 for r in parsed["results"] if r["flag"] not in ("", "N")),
                                      "collected": parsed["collected_at"].date().isoformat() if parsed["collected_at"] else None,
                                      "identifiers": parsed["ids"][:6], "birth_date": parsed.get("birth") or None,
                                      "candidates": matches[:5]})
        db.add(msg)
        await db.flush()
        if len(matches) == 1:
            msg.patient_id, msg.status = matches[0], "filed"
            msg.summary = {**msg.summary, "filed": await file_results(db, feed, msg, parsed, matches[0])}
        await _notify(db, feed, msg)
        outcomes.append({"control_id": parsed["control_id"], "code": "AA", "status": msg.status, "parsed": parsed})
    feed.last_received_at = _now()
    return outcomes


async def _notify(db, feed: LabFeed, msg: LabFeedMessage):
    """Bell notices: results needing a patient go to care coordinators; results outside range to the patient's
    clinician. Titles carry no patient details (they can be pushed to a phone)."""
    from models import ClinicianNotification, DigestSubscription
    from workspace_auth import public_url
    lab = LAB_NAMES.get(feed.lab, feed.label)
    if msg.status == "unmatched":
        subs = (await db.scalars(select(DigestSubscription).where(DigestSubscription.clinic_id == feed.clinic_id))).all()
        who = {s.clinician_id for s in subs if s.role == "care_coordinator"} or {s.clinician_id for s in subs} or {feed.created_by}
        title, body, link = f"A {lab} result needs a patient", "Open the lab inbox to file it.", f"{public_url()}/lab-inbox"
    elif msg.summary.get("abnormal"):
        patient = await db.get(Patient, msg.patient_id)
        who = {patient.assigned_clinician_id}
        title, body = f"New {lab} results outside range", f"{msg.summary['abnormal']} result(s) flagged by the lab."
        link = f"{public_url()}/patient?id={msg.patient_id}&tab=labs"
    else:
        return
    for clinician in sorted(who):
        db.add(ClinicianNotification(id=f"lab:{msg.id[:40]}:{clinician}"[:64], clinic_id=feed.clinic_id, clinician_id=clinician,
                                     kind="lab_result", title=title, body=body, link=link, created_at=_now()))


# ---------- inbound HTTPS ----------

@router.post("/api/v1/lab-feeds/{feed_id}/messages")
async def inbound(feed_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """For the interface engine. Body: HL7 v2 text. Auth: Authorization: Bearer <feed token>. Reply: HL7 ACK."""
    feed = await db.get(LabFeed, feed_id)
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not feed or feed.transport != "https" or not token or not hmac.compare_digest(_hash(token), feed.token_hash):
        raise HTTPException(401, "Unknown feed or wrong token.")
    if feed.status != "active":
        raise HTTPException(409, "This lab feed is paused.")
    body = await request.body()
    if len(body) > MAX_BYTES:
        raise HTTPException(413, "Send at most 2 MB per request.")
    outcomes = await receive(db, feed, body.decode("utf-8", errors="replace"))
    if not outcomes:
        raise HTTPException(422, "No HL7 message (MSH segment) in the body.")
    feed.last_error = next((o["error"] for o in outcomes if o.get("error")), None)
    text = "".join(ack(o["parsed"] or {"control_id": o["control_id"]}, o["code"], o.get("error", "")) for o in outcomes)
    return Response(text, media_type="x-application/hl7-v2+er7")


# ---------- S3 drop (SFTP via AWS Transfer Family) ----------

def _s3():
    import boto3
    return boto3.client("s3", region_name=os.getenv("AWS_REGION", "us-east-1"))


async def poll_s3(clinic: Optional[str] = None) -> Dict[str, int]:
    bucket = os.getenv("LAB_FEED_BUCKET")
    if not bucket:
        return {"status": "not_configured"}
    s3, counts = _s3(), {"files": 0, "messages": 0, "failed": 0}
    async with SessionLocal.begin() as db:
        feeds = (await db.scalars(select(LabFeed).where(LabFeed.transport == "s3", LabFeed.status == "active",
                                                        LabFeed.clinic_id == (clinic or configured_clinic())))).all()
        for feed in feeds:
            prefix = (feed.s3_prefix or f"{feed.clinic_id}/{feed.id}").rstrip("/") + "/incoming/"
            listing = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=200)
            for obj in listing.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/") or obj.get("Size", 0) > MAX_BYTES:
                    continue
                counts["files"] += 1
                text = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8", errors="replace")
                try:
                    async with db.begin_nested():
                        outcomes = await receive(db, feed, text)
                    bad = [o for o in outcomes if o["code"] != "AA"]
                    counts["messages"] += len(outcomes) - len(bad)
                    target = "failed" if bad or not outcomes else "processed"
                    feed.last_error = bad[0].get("error") if bad else None
                except Exception as error:  # keep the file for a person to look at
                    target, feed.last_error = "failed", type(error).__name__
                counts["failed"] += target == "failed"
                dest = key.replace("/incoming/", f"/{target}/", 1)
                s3.copy_object(Bucket=bucket, CopySource={"Bucket": bucket, "Key": key}, Key=dest, ServerSideEncryption="aws:kms")
                s3.delete_object(Bucket=bucket, Key=key)
    return counts


async def scheduled_poll():
    await poll_s3()


# ---------- admin ----------

class FeedIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    lab: str = Field(pattern=r"^(quest|labcorp|other)$")
    label: Optional[str] = Field(None, max_length=120)
    account_number: Optional[str] = Field(None, max_length=40)
    transport: str = Field("https", pattern=r"^(https|s3)$")


def _feed(f: LabFeed):
    return {"id": f.id, "lab": f.lab, "label": f.label, "account_number": f.account_number, "transport": f.transport,
            "s3_prefix": f.s3_prefix, "status": f.status, "created_at": f.created_at.isoformat(),
            "last_received_at": f.last_received_at.isoformat() if f.last_received_at else None, "last_error": f.last_error,
            "endpoint": f"/api/v1/lab-feeds/{f.id}/messages" if f.transport == "https" else None}


@router.get("/api/v1/admin/lab-feeds")
async def list_feeds(request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    rows = (await db.scalars(select(LabFeed).where(LabFeed.clinic_id == admin["clinic_id"]).order_by(LabFeed.created_at))).all()
    return {"feeds": [_feed(f) for f in rows], "s3_bucket_configured": bool(os.getenv("LAB_FEED_BUCKET"))}


@router.post("/api/v1/admin/lab-feeds", status_code=201)
async def create_feed(payload: FeedIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Returns the feed's token once. Give it to whoever runs the interface; Herald keeps only its hash."""
    admin = require_admin(request)
    token = secrets.token_urlsafe(32)
    fid = str(uuid.uuid4())
    f = LabFeed(id=fid, clinic_id=admin["clinic_id"], lab=payload.lab, label=payload.label or LAB_NAMES[payload.lab],
                account_number=payload.account_number, transport=payload.transport,
                s3_prefix=f"{admin['clinic_id']}/{fid}" if payload.transport == "s3" else None,
                token_hash=_hash(token), status="active", created_by=admin["clinician_id"], created_at=_now())
    db.add(f)
    await db.flush()
    return {**_feed(f), "token": token if payload.transport == "https" else None}


@router.post("/api/v1/admin/lab-feeds/{feed_id}/{action}")
async def feed_action(feed_id: str, action: str, request: Request, db: AsyncSession = Depends(get_db)):
    admin = require_admin(request)
    f = await db.get(LabFeed, feed_id)
    if not f or f.clinic_id != admin["clinic_id"]:
        raise HTTPException(404, "Lab feed not found.")
    if action == "pause":
        f.status = "paused"
    elif action == "resume":
        f.status = "active"
    elif action == "rotate-token":
        token = secrets.token_urlsafe(32)
        f.token_hash = _hash(token)
        return {**_feed(f), "token": token}
    else:
        raise HTTPException(404, "Unknown action.")
    return _feed(f)


# ---------- lab inbox (unmatched results) ----------

@router.get("/api/v1/doctor/lab-inbox")
async def lab_inbox(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.scalars(select(LabFeedMessage).where(LabFeedMessage.clinic_id == staff["clinic_id"],
                                                          LabFeedMessage.status == "unmatched")
                             .order_by(LabFeedMessage.received_at.desc()).limit(200))).all()
    return {"messages": [{"id": m.id, "received_at": m.received_at.isoformat(), **m.summary} for m in rows]}


class MatchIn(BaseModel):
    patient_id: str = Field(min_length=1, max_length=64)
    remember_identifier: Optional[str] = Field(None, max_length=128)


@router.post("/api/v1/doctor/lab-inbox/{message_id}/match")
async def match(message_id: str, payload: MatchIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Staff choose the patient. Optionally remember the lab's identifier as an MRN so the next result files itself."""
    staff = require_operator(request)
    msg = await db.get(LabFeedMessage, message_id, with_for_update=True)
    if not msg or msg.clinic_id != staff["clinic_id"] or msg.status != "unmatched":
        raise HTTPException(404, "Unmatched result not found.")
    patient = await db.scalar(select(Patient).where(Patient.id == payload.patient_id, Patient.clinic_id == staff["clinic_id"]))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    feed = await db.get(LabFeed, msg.feed_id)
    parsed = parse_oru(_cipher().decrypt(msg.content.encode()).decode())
    if payload.remember_identifier:
        if payload.remember_identifier not in parsed["ids"]:
            raise HTTPException(422, "That identifier isn't in this result.")
        await db.execute(insert(PatientExternalId).values(clinic_id=msg.clinic_id, system="mrn", value=payload.remember_identifier,
                                                          patient_id=patient.id).on_conflict_do_nothing())
    msg.patient_id, msg.status, msg.matched_by = patient.id, "filed", staff["clinician_id"]
    msg.summary = {**msg.summary, "filed": await file_results(db, feed, msg, parsed, patient.id)}
    return {"id": msg.id, "status": msg.status, "filed": msg.summary["filed"]}


@router.post("/api/v1/jobs/poll-lab-feeds")
async def poll_job():
    return await poll_s3()
