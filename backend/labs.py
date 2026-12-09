"""Lab results: from the clinic's EHR (FHIR R4 Observation, category laboratory) or from an uploaded PDF.

EHR: the same SMART Backend Services credentials as the schedule pull. Patients are matched only through
their linked FHIR Patient id (patient_external_ids, system = FHIR_BASE_URL).

PDF: staff upload a lab report. The file is stored encrypted. Herald reads the text layer and proposes
values for common primary-care markers as drafts. Nothing reaches the chart, the cohort dashboard or the
patient until a staff member confirms each draft (and can correct it). Scanned PDFs with no text layer
produce no drafts; staff enter those values by hand from the stored file."""
import io
import os
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from patient_language import LAB_PLAIN_ES, lang_of, t
from models import LabDocument, LabResult, Patient, PatientExternalId, get_db
from patient_access import PatientDB, patient_session
from patient_portal import _zone
from workspace_auth import clinic_id, require_operator

router = APIRouter(tags=["Labs"])
MAX_PDF_BYTES = 10 * 1024 * 1024

# LOINC code -> name, unit, default reference range (low, high), plain-language name, PDF synonyms.
MARKERS: Dict[str, dict] = {
    "4548-4": {"name": "Hemoglobin A1c", "unit": "%", "range": (None, 5.7), "plain": "Average blood sugar (A1c)",
               "synonyms": [r"hemoglobin a1c", r"hba1c", r"\ba1c\b", r"glycated hemoglobin"]},
    "1558-6": {"name": "Glucose, fasting", "unit": "mg/dL", "range": (70, 99), "plain": "Fasting blood sugar",
               "synonyms": [r"glucose,?\s*fasting", r"fasting glucose"]},
    "2345-7": {"name": "Glucose", "unit": "mg/dL", "range": (70, 99), "plain": "Blood sugar",
               "synonyms": [r"^glucose\b(?!,?\s*fasting)"]},
    "2093-3": {"name": "Cholesterol, total", "unit": "mg/dL", "range": (None, 200), "plain": "Total cholesterol",
               "synonyms": [r"total cholesterol", r"cholesterol,?\s*total", r"^cholesterol\b"]},
    "13457-7": {"name": "LDL cholesterol", "unit": "mg/dL", "range": (None, 100), "plain": "LDL (\"bad\") cholesterol",
                "synonyms": [r"ldl[\s-]*(?:cholesterol|chol|c)?(?:\s*\(calc\))?", r"low density lipoprotein"]},
    "2085-9": {"name": "HDL cholesterol", "unit": "mg/dL", "range": (40, None), "plain": "HDL (\"good\") cholesterol",
               "synonyms": [r"hdl[\s-]*(?:cholesterol|chol|c)?", r"high density lipoprotein"]},
    "2571-8": {"name": "Triglycerides", "unit": "mg/dL", "range": (None, 150), "plain": "Triglycerides",
               "synonyms": [r"triglycerides?"]},
    "2160-0": {"name": "Creatinine", "unit": "mg/dL", "range": (0.6, 1.3), "plain": "Kidney function (creatinine)",
               "synonyms": [r"^creatinine\b(?!.*(?:ratio|urine))", r"creatinine,?\s*serum"]},
    "33914-3": {"name": "eGFR", "unit": "mL/min/1.73m2", "range": (60, None), "plain": "Kidney filtering rate (eGFR)",
                "synonyms": [r"\begfr\b", r"estimated gfr", r"glomerular filtration"]},
    "9318-7": {"name": "Urine albumin/creatinine ratio", "unit": "mg/g", "range": (None, 30), "plain": "Protein in urine (UACR)",
               "synonyms": [r"albumin\s*/\s*creatinine", r"\buacr\b", r"microalbumin\s*/\s*creat"]},
    "2823-3": {"name": "Potassium", "unit": "mmol/L", "range": (3.5, 5.1), "plain": "Potassium",
               "synonyms": [r"^potassium\b", r"^k\+?\b"]},
    "2951-2": {"name": "Sodium", "unit": "mmol/L", "range": (135, 145), "plain": "Sodium",
               "synonyms": [r"^sodium\b", r"^na\+?\b"]},
    "3094-0": {"name": "BUN", "unit": "mg/dL", "range": (7, 20), "plain": "Kidney waste (BUN)",
               "synonyms": [r"\bbun\b(?!\s*/)", r"urea nitrogen(?!\s*/)"]},
    "1742-6": {"name": "ALT", "unit": "U/L", "range": (7, 56), "plain": "Liver enzyme (ALT)",
               "synonyms": [r"^alt\b", r"alanine aminotransferase", r"\bsgpt\b"]},
    "3016-3": {"name": "TSH", "unit": "mIU/L", "range": (0.4, 4.0), "plain": "Thyroid (TSH)",
               "synonyms": [r"\btsh\b", r"thyroid stimulating"]},
}
NUMBER = r"(?P<value>[<>]?\s*\d+(?:\.\d+)?)"
RANGE = r"(?P<range>(?:\d+(?:\.\d+)?\s*[-–]\s*\d+(?:\.\d+)?)|(?:[<>]=?\s*\d+(?:\.\d+)?))"


def _cipher():
    key = os.getenv("WINSLOW_DOCUMENT_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        return Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_DOCUMENT_KEY before uploading lab reports.") from error


def _now():
    return datetime.now(timezone.utc)


def flag_for(value, low, high):
    if value is None:
        return None
    if low is not None and value < low:
        return "L"
    if high is not None and value > high:
        return "H"
    return "N"


def parse_range(text: Optional[str]):
    if not text:
        return None, None
    text = text.replace("–", "-").strip()
    if m := re.match(r"^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$", text):
        return float(m.group(1)), float(m.group(2))
    if m := re.match(r"^<=?\s*(\d+(?:\.\d+)?)$", text):
        return None, float(m.group(1))
    if m := re.match(r"^>=?\s*(\d+(?:\.\d+)?)$", text):
        return float(m.group(1)), None
    return None, None


# ---------- PDF extraction ----------

def pdf_text(content: bytes):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n".join((page.extract_text() or "") for page in reader.pages), len(reader.pages)
    except Exception as error:  # malformed or encrypted PDFs
        raise HTTPException(422, "This file couldn't be read as a PDF.") from error


# Result flags printed between the value and the range: Quest uses H/L, Labcorp spells High/Low.
FLAG_WORDS = {"h": "H", "high": "H", "hh": "H", "l": "L", "low": "L", "ll": "L", "a": "A", "abnormal": "A",
              "abn": "A", "critical": "A", "*": "A", "!": "A"}
UNITS = r"(%(?: of total hgb)?|mg/dl|mmol/l|ml/min/1\.73(?:\s?m2)?|mg/g(?: creat)?|u/l|iu/l|miu/l|uiu/ml|ng/ml|g/dl)"


def detect_lab(text: str) -> Optional[str]:
    lower = text.lower()
    if "quest diagnostics" in lower:
        return "Quest Diagnostics"
    if "labcorp" in lower or "laboratory corporation of america" in lower:
        return "Labcorp"
    return None


def _normalize(line: str) -> str:
    line = " ".join(line.split()).replace("–", "-")
    # Quest prints "> OR = 60" and "<OR=5.6"
    return re.sub(r"([<>])\s*or\s*=\s*", r"\1=", line, flags=re.I)


def extract_values(text: str):
    """Proposes (code, value, unit, range text, flag, line) per known marker, first match wins. Drafts only.
    Reads the common report layouts: Quest ("LDL-CHOLESTEROL 131 H <100 mg/dL"), Labcorp ("Glucose 01 105 High
    98 11/02/2025 mg/dL 70-99", with a test-number column and a previous-result column) and plain tables."""
    found, seen = [], set()
    for raw in text.splitlines():
        line = _normalize(raw)
        lower = line.lower()
        for code, marker in MARKERS.items():
            if code in seen:
                continue
            for syn in marker["synonyms"]:
                m = re.search(syn, lower)
                if not m:
                    continue
                rest = line[m.end():]
                # Labcorp test-number column ("01") sits before the result.
                rest = re.sub(r"^([^\d<>]*?)\b0\d\s+(?=[<>]?\s*\d)", r"\1 ", rest, count=1)
                v = re.search(NUMBER, rest)
                if not v:
                    break
                after = rest[v.end():].strip()
                flag = None
                token = re.match(r"^(\S+)\s*", after)
                if token and token.group(1).lower() in FLAG_WORDS:
                    flag, after = FLAG_WORDS[token.group(1).lower()], after[token.end():]
                # Labcorp's previous result and date come next; skip them so they aren't read as the range.
                after = re.sub(r"^[<>]?\d+(?:\.\d+)?\s+\d{1,2}/\d{1,2}/\d{2,4}\s*", "", after)
                unit = re.search(UNITS, after, re.I)
                rng = re.search(RANGE, after)
                value = v.group("value").replace(" ", "")
                found.append({"code": code, "value": float(value.lstrip("<>")), "comparator": value[0] if value[0] in "<>" else None,
                              "unit": unit.group(1) if unit else marker["unit"], "range": rng.group("range") if rng else None,
                              "report_flag": flag, "line": line[:200]})
                seen.add(code)
                break
    return found


def collected_date(text: str) -> Optional[date]:
    m = re.search(r"(?:collected|collection date|date collected|specimen collected|date of service)[^\d\n]{0,20}"
                  r"(\d{1,2})/(\d{1,2})/(\d{2,4})", text, re.I)
    if not m:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, day)
    except ValueError:
        return None


# ---------- EHR pull ----------

def parse_observation(resource: dict):
    if resource.get("resourceType") != "Observation" or resource.get("status") in ("entered-in-error", "cancelled"):
        return None
    codings = (resource.get("code") or {}).get("coding") or []
    loinc = next((c for c in codings if "loinc" in (c.get("system") or "")), codings[0] if codings else None)
    if not loinc:
        return None
    code = loinc.get("code")
    quantity = resource.get("valueQuantity") or {}
    when = resource.get("effectiveDateTime") or resource.get("issued")
    if not when:
        return None
    ref = (resource.get("referenceRange") or [{}])[0]
    low, high = (ref.get("low") or {}).get("value"), (ref.get("high") or {}).get("value")
    if low is None and high is None and code in MARKERS:
        low, high = MARKERS[code]["range"]
    interp = ((resource.get("interpretation") or [{}])[0].get("coding") or [{}])[0].get("code")
    value = quantity.get("value")
    return {"code": code, "name": (MARKERS.get(code) or {}).get("name") or loinc.get("display") or (resource.get("code") or {}).get("text") or code,
            "value": value, "value_text": resource.get("valueString"), "unit": quantity.get("unit") or quantity.get("code"),
            "ref_low": low, "ref_high": high, "ref_text": ref.get("text"),
            "flag": {"L": "L", "LL": "L", "H": "H", "HH": "H", "N": "N", "A": "A"}.get(interp) or flag_for(value, low, high),
            "collected_at": datetime.fromisoformat(when.replace("Z", "+00:00")) if "T" in when
            else datetime.combine(date.fromisoformat(when[:10]), time(12), _zone()),
            "source_ref": f"fhir:{resource.get('id')}"}


async def store_ehr_results(db, clinic: str, patient_id: str, bundle: dict):
    stored = 0
    for entry in bundle.get("entry") or []:
        parsed = parse_observation(entry.get("resource") or {})
        if not parsed:
            continue
        # Fallback only: skip a result a direct lab feed already delivered (same test, same collection day).
        day = parsed["collected_at"].astimezone(_zone()).date()
        if await db.scalar(select(LabResult.id).where(
                LabResult.clinic_id == clinic, LabResult.patient_id == patient_id, LabResult.code == parsed["code"],
                LabResult.source.in_(("quest", "labcorp", "other")),
                LabResult.collected_at >= datetime.combine(day, datetime.min.time(), _zone()),
                LabResult.collected_at < datetime.combine(day + timedelta(days=1), datetime.min.time(), _zone())).limit(1)):
            continue
        values = {"id": str(uuid.uuid4()), "clinic_id": clinic, "patient_id": patient_id, "source": "ehr", "status": "final",
                  "created_at": _now(), **parsed}
        stmt = insert(LabResult).values(**values)
        await db.execute(stmt.on_conflict_do_update(constraint="uq_lab_source_ref",
                                                    set_={k: stmt.excluded[k] for k in parsed}))
        stored += 1
    return stored


async def pull_labs(db, clinic: str, patient_ids: Optional[List[str]] = None, since_days: int = 400):
    from visit_prep import client_assertion, fhir_configured
    if not fhir_configured():
        return {"status": "not_configured"}
    base = os.environ["FHIR_BASE_URL"].rstrip("/")
    query = select(PatientExternalId).where(PatientExternalId.clinic_id == clinic, PatientExternalId.system == base)
    if patient_ids:
        query = query.where(PatientExternalId.patient_id.in_(patient_ids))
    links = (await db.scalars(query)).all()
    since = (datetime.now(_zone()).date() - timedelta(days=since_days)).isoformat()
    result = {"status": "synced", "patients": len(links), "results": 0, "failed": []}
    async with httpx.AsyncClient(timeout=30) as client:
        token = await client.post(os.environ["FHIR_TOKEN_URL"], data={
            "grant_type": "client_credentials",
            "scope": os.getenv("FHIR_LAB_SCOPE", "system/Observation.read"),
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": client_assertion()})
        token.raise_for_status()
        headers = {"Authorization": "Bearer " + token.json()["access_token"], "Accept": "application/fhir+json"}
        for link in links:
            try:
                url, pages = f"{base}/Observation", 0
                params = [("patient", link.value), ("category", "laboratory"), ("date", "ge" + since), ("_count", "100")]
                while url and pages < 10:
                    reply = await client.get(url, params=params if pages == 0 else None, headers=headers)
                    reply.raise_for_status()
                    bundle = reply.json()
                    async with db.begin_nested():
                        result["results"] += await store_ehr_results(db, clinic, link.patient_id, bundle)
                    url = next((l["url"] for l in bundle.get("link") or [] if l.get("relation") == "next"), None)
                    pages += 1
            except (httpx.HTTPError, ValueError, KeyError):
                result["failed"].append(link.patient_id)
    return result


# ---------- views ----------

def _result(r: LabResult):
    marker = MARKERS.get(r.code, {})
    return {"id": r.id, "code": r.code, "name": r.name, "plain_name": marker.get("plain", r.name), "value": r.value,
            "value_text": r.value_text, "unit": r.unit, "ref_low": r.ref_low, "ref_high": r.ref_high, "ref_text": r.ref_text,
            "flag": r.flag, "collected_at": r.collected_at.isoformat(), "source": r.source, "status": r.status,
            "document_id": r.document_id}


def group_markers(rows: List[LabResult]):
    markers: Dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: r.collected_at):
        m = markers.setdefault(r.code, {"code": r.code, "name": r.name, "plain_name": MARKERS.get(r.code, {}).get("plain", r.name),
                                        "unit": r.unit, "history": []})
        m["history"].append({"date": r.collected_at.date().isoformat(), "value": r.value, "flag": r.flag, "source": r.source,
                             "ref_low": r.ref_low, "ref_high": r.ref_high})
    for m in markers.values():
        m["latest"] = m["history"][-1]
    order = list(MARKERS)
    return sorted(markers.values(), key=lambda m: (order.index(m["code"]) if m["code"] in order else 99, m["name"]))


async def _patient(db, patient_id, clinic) -> Patient:
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic,
                                                    Patient.is_active.is_(True)))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return patient


@router.get("/api/v1/doctor/patients/{patient_id}/labs")
async def patient_labs(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(select(LabResult).where(LabResult.patient_id == patient_id,
                                                     LabResult.clinic_id == staff["clinic_id"]))).all()
    docs = (await db.scalars(select(LabDocument).where(LabDocument.patient_id == patient_id,
                                                       LabDocument.clinic_id == staff["clinic_id"])
                             .order_by(LabDocument.uploaded_at.desc()))).all()
    return {"markers": group_markers([r for r in rows if r.status == "final"]),
            "drafts": [_result(r) for r in sorted(rows, key=lambda r: r.name) if r.status == "draft"],
            "documents": [{"id": d.id, "filename": d.filename, "pages": d.pages, "status": d.status, "extracted": d.extracted, "lab_name": d.lab_name,
                           "uploaded_at": d.uploaded_at.isoformat()} for d in docs],
            "known_markers": [{"code": c, "name": m["name"], "unit": m["unit"]} for c, m in MARKERS.items()],
            "ehr_connected": bool(os.getenv("FHIR_BASE_URL"))}


class LabIn(BaseModel):
    code: str = Field(max_length=40)
    name: Optional[str] = Field(None, max_length=120)
    value: float
    unit: Optional[str] = Field(None, max_length=40)
    collected_on: date
    ref_low: Optional[float] = None
    ref_high: Optional[float] = None


def _ranges(code, low, high):
    if low is None and high is None and code in MARKERS:
        return MARKERS[code]["range"]
    return low, high


@router.post("/api/v1/doctor/patients/{patient_id}/labs", status_code=201)
async def add_lab(patient_id: str, payload: LabIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    if payload.collected_on > datetime.now(_zone()).date():
        raise HTTPException(422, "The collection date can't be in the future.")
    low, high = _ranges(payload.code, payload.ref_low, payload.ref_high)
    marker = MARKERS.get(payload.code, {})
    rid = str(uuid.uuid4())
    row = LabResult(id=rid, clinic_id=staff["clinic_id"], patient_id=patient_id, code=payload.code,
                    name=payload.name or marker.get("name") or payload.code, value=payload.value,
                    unit=payload.unit or marker.get("unit"), ref_low=low, ref_high=high, flag=flag_for(payload.value, low, high),
                    collected_at=datetime.combine(payload.collected_on, time(12), _zone()), source="manual",
                    source_ref=f"manual:{rid}", status="final", created_at=_now(), confirmed_by=staff["clinician_id"])
    db.add(row)
    await db.flush()
    return _result(row)


@router.post("/api/v1/doctor/patients/{patient_id}/lab-documents", status_code=201)
async def upload_pdf(patient_id: str, request: Request, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    content = await file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(413, "Lab reports must be 10 MB or smaller.")
    if not content.startswith(b"%PDF"):
        raise HTTPException(422, "Upload the lab report as a PDF.")
    text, pages = pdf_text(content)
    doc = LabDocument(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], patient_id=patient_id,
                      filename=(file.filename or "lab-report.pdf")[:200], encrypted_content=_cipher().encrypt(content),
                      size_bytes=len(content), pages=pages, status="needs_review", uploaded_by=staff["clinician_id"],
                      uploaded_at=_now())
    db.add(doc)
    found_date = collected_date(text)
    when = found_date or datetime.now(_zone()).date()
    doc.lab_name = detect_lab(text)
    drafts = []
    for found in extract_values(text):
        marker = MARKERS[found["code"]]
        low, high = parse_range(found["range"])
        low, high = _ranges(found["code"], low, high)
        rid = str(uuid.uuid4())
        drafts.append(LabResult(id=rid, clinic_id=staff["clinic_id"], patient_id=patient_id, code=found["code"],
                                name=marker["name"], value=found["value"], unit=found["unit"], ref_low=low, ref_high=high,
                                ref_text=found["range"], flag=flag_for(found["value"], low, high),
                                collected_at=datetime.combine(when, time(12), _zone()), source="pdf",
                                source_ref=f"pdf:{doc.id}:{found['code']}", status="draft", document_id=doc.id,
                                created_at=_now()))
    doc.extracted = len(drafts)
    await db.flush()
    db.add_all(drafts)
    await db.flush()
    return {"document_id": doc.id, "pages": pages, "drafts": [_result(d) for d in drafts],
            "collected_on": when.isoformat(), "collected_on_found": bool(found_date), "lab_name": doc.lab_name,
            "text_found": bool(text.strip()),
            "note": "Check each value against the report, then confirm it." if drafts else
                    "No values could be read from this file. Enter them by hand from the report."}


@router.get("/api/v1/doctor/lab-documents/{document_id}/file")
async def download_pdf(document_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    doc = await db.get(LabDocument, document_id)
    if not doc or doc.clinic_id != staff["clinic_id"]:
        raise HTTPException(404, "Document not found.")
    request.state.patient_id = doc.patient_id  # access log
    try:
        content = _cipher().decrypt(doc.encrypted_content)
    except InvalidToken as error:
        raise HTTPException(503, "The document can't be decrypted with the current key.") from error
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", doc.filename)}"', "Cache-Control": "no-store"})


class ConfirmIn(BaseModel):
    value: Optional[float] = None
    unit: Optional[str] = Field(None, max_length=40)
    collected_on: Optional[date] = None
    ref_low: Optional[float] = None
    ref_high: Optional[float] = None


async def _draft(db, result_id, staff) -> LabResult:
    row = await db.get(LabResult, result_id)
    if not row or row.clinic_id != staff["clinic_id"] or row.status != "draft":
        raise HTTPException(404, "Draft lab value not found.")
    return row


async def _close_document(db, document_id):
    if document_id and not await db.scalar(select(LabResult.id).where(LabResult.document_id == document_id,
                                                                      LabResult.status == "draft").limit(1)):
        doc = await db.get(LabDocument, document_id)
        if doc:
            doc.status = "reviewed"


@router.post("/api/v1/doctor/labs/{result_id}/confirm")
async def confirm(result_id: str, payload: ConfirmIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    row = await _draft(db, result_id, staff)
    if payload.value is not None:
        row.value = payload.value
    if payload.unit:
        row.unit = payload.unit
    if payload.collected_on:
        row.collected_at = datetime.combine(payload.collected_on, time(12), _zone())
    if payload.ref_low is not None or payload.ref_high is not None:
        row.ref_low, row.ref_high = payload.ref_low, payload.ref_high
    row.flag = flag_for(row.value, row.ref_low, row.ref_high)
    row.status, row.confirmed_by = "final", staff["clinician_id"]
    await db.flush()
    await _close_document(db, row.document_id)
    return _result(row)


@router.delete("/api/v1/doctor/labs/{result_id}")
async def discard(result_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    row = await _draft(db, result_id, staff)
    document_id = row.document_id
    await db.delete(row)
    await db.flush()
    await _close_document(db, document_id)
    return {"status": "discarded"}


@router.post("/api/v1/doctor/patients/{patient_id}/labs/sync")
async def sync_patient(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await _patient(db, patient_id, staff["clinic_id"])
    try:
        return await pull_labs(db, staff["clinic_id"], [patient_id])
    except (httpx.HTTPError, KeyError, OSError) as error:
        raise HTTPException(502, "The EHR could not be reached. Try again later.") from error


@router.post("/api/v1/jobs/sync-labs")
async def sync_labs_job(db: AsyncSession = Depends(get_db)):
    try:
        return await pull_labs(db, clinic_id(), since_days=30)
    except (httpx.HTTPError, KeyError, OSError) as error:
        raise HTTPException(502, "The EHR could not be reached. Retry later.") from error


@router.get("/api/v1/patient/my-labs")
async def my_labs(db: PatientDB, patient=Depends(patient_session)):
    rows = (await db.scalars(select(LabResult).where(LabResult.patient_id == patient.id, LabResult.status == "final"))).all()
    markers = group_markers(rows)
    if lang_of(patient) == "es":
        for m in markers:
            m["plain_name"] = LAB_PLAIN_ES.get(m["code"], m["plain_name"])
    return {"markers": markers, "note": t(lang_of(patient), "labs.note")}
