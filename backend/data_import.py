"""Bulk import of a clinic's existing data: patients (enrolled or a comparison group that is not enrolled),
office BP, weight and labs, from a CSV or Excel export. Comparison patients live in Herald for trends and
studies only: they get no invites, no alerts, no worklist rows and no agent suggestions.

Rules: patients are matched by MRN only, never by name. A new MRN creates a patient only when the row has
a name and an age. Office BP is stored as its own kind ("office_blood_pressure"), so it never mixes with
home readings, goals or alerts. Preview checks every row and saves nothing."""
import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean, median
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from clinic_admin import require_admin
from clinical_formats import READERS, detect
from labs import MARKERS
from models import AssessmentAssignment, LabResult, Patient, PatientExternalId, SpotObservation, get_db
from preventive_metrics import _zone, bp_goal_for
from workspace_auth import require_operator

router = APIRouter(tags=["Data import"])
MAX_BYTES = 5 * 1024 * 1024
LAB_COLUMNS = {"a1c": "4548-4", "hba1c": "4548-4", "ldl": "13457-7", "total_cholesterol": "2093-3", "cholesterol": "2093-3",
               "egfr": "33914-3", "uacr": "9318-7", "glucose": "1558-6", "fasting_glucose": "1558-6"}
ALIASES = {"medical_record_number": "mrn", "patient_mrn": "mrn", "patient_name": "name", "full_name": "name",
           "visit_date": "date", "encounter_date": "date", "service_date": "date", "sbp": "systolic", "dbp": "diastolic",
           "bp_systolic": "systolic", "bp_diastolic": "diastolic", "cohort": "group", "enrollment": "group"}


def _now():
    return datetime.now(timezone.utc)


def _key(header) -> str:
    k = str(header or "").strip().lower().replace(" ", "_").replace("-", "_")
    return ALIASES.get(k, k)


def read_table(raw: bytes, filename: str) -> List[Dict[str, str]]:
    """Rows of a CSV (UTF-8) or the first sheet of an .xlsx, with normalized lower-case headers."""
    if filename.lower().endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        from openpyxl import load_workbook
        try:
            sheet = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).worksheets[0]
        except Exception as error:
            raise HTTPException(422, "Couldn't open the Excel file. Save it as .xlsx or CSV.") from error
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            return []
        headers = [_key(h) for h in values[0]]
        out = []
        for row in values[1:]:
            if all(v in (None, "") for v in row):
                continue
            out.append({h: (v.date().isoformat() if isinstance(v, datetime) else v.isoformat() if isinstance(v, date)
                            else "" if v is None else str(v).strip()) for h, v in zip(headers, row)})
        return out
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        return [{_key(k): (v or "").strip() for k, v in r.items() if k is not None} for r in reader]
    except (UnicodeDecodeError, csv.Error) as error:
        raise HTTPException(422, "Save the spreadsheet as CSV (UTF-8) or .xlsx and try again.") from error


def parse_day(text: str) -> date:
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19] if "T" in text else text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Couldn't read the date '{text}' (use YYYY-MM-DD or MM/DD/YYYY)")


def _num(row, key, low, high) -> Optional[float]:
    text = row.get(key, "")
    if text == "":
        return None
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        raise ValueError(f"{key} '{text}' isn't a number")
    if not low <= value <= high:
        raise ValueError(f"{key} {value:g} is outside {low}-{high}")
    return value


def _flag(code: str, value: float) -> str:
    low, high = MARKERS[code]["range"]
    return "H" if high is not None and value > high else "L" if low is not None and value < low else "N"


@router.post("/api/v1/admin/import/patients")
async def import_patients(request: Request, file: UploadFile = File(...), preview: bool = Form(True),
                          default_group: str = Form("comparison"), db: AsyncSession = Depends(get_db)):
    """Accepts CSV, Excel (.xlsx), HL7 v2 (ORU/ADT), FHIR R4 JSON (Bundle or resource) and C-CDA XML.
    Spreadsheets: one row per visit or result. Columns: mrn (required); name and age (to add a new patient); group
    (enrolled or comparison, else default_group); date; systolic and diastolic (office BP); weight; and any of
    a1c, ldl, total_cholesterol, egfr, uacr, glucose. Rows for the same MRN add to one patient."""
    admin = require_admin(request)
    clinic = admin["clinic_id"]
    if default_group not in ("enrolled", "comparison"):
        raise HTTPException(422, "Choose enrolled or comparison.")
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Keep the file under 5 MB, or split it.")
    fmt = detect(raw, file.filename or "")
    notes: List[str] = []
    if fmt == "pdf":
        raise HTTPException(422, "PDF lab reports are read one patient at a time: upload them on the patient's Labs tab.")
    if fmt in READERS:
        try:
            parsed = READERS[fmt](raw)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        rows, notes = parsed.rows(), parsed.notes()
    else:
        rows = read_table(raw, file.filename or "")
    if not rows:
        raise HTTPException(422, "The file has no rows.")
    if "mrn" not in rows[0]:
        raise HTTPException(422, "Add an mrn column. Herald matches patients by MRN, never by name.")
    mrns = {r["mrn"] for r in rows if r.get("mrn")}
    linked: Dict[str, set] = defaultdict(set)
    for ext in (await db.scalars(select(PatientExternalId).where(PatientExternalId.clinic_id == clinic,
                                                                PatientExternalId.value.in_(mrns or {""})))).all():
        linked[ext.value].add(ext.patient_id)
    patients = {p.id: p for p in (await db.scalars(select(Patient).where(
        Patient.clinic_id == clinic, Patient.id.in_({pid for s in linked.values() for pid in s} or {""})))).all()}
    seen = set()
    for o in (await db.scalars(select(SpotObservation).where(
            SpotObservation.clinic_id == clinic, SpotObservation.patient_id.in_(list(patients) or [""]),
            SpotObservation.origin == "import"))).all():
        seen.add((o.patient_id, o.observation.get("kind"), o.measured_at.astimezone(_zone()).date()))
    for lab in (await db.scalars(select(LabResult).where(LabResult.clinic_id == clinic, LabResult.patient_id.in_(list(patients) or [""]),
                                                         LabResult.source == "import"))).all():
        seen.add((lab.patient_id, lab.code, lab.collected_at.astimezone(_zone()).date()))
    for a in (await db.scalars(select(AssessmentAssignment).where(
            AssessmentAssignment.clinic_id == clinic, AssessmentAssignment.patient_id.in_(list(patients) or [""]),
            AssessmentAssignment.status == "completed"))).all():
        seen.add((a.patient_id, f"assessment:{a.form_key}", a.completed_at.astimezone(_zone()).date()))
    created: Dict[str, Patient] = {}
    counts = {"patients_new": 0, "patients_matched": 0, "office_bp": 0, "weight": 0, "labs": 0, "assessments": 0}
    matched_ids, skipped, today = set(), [], datetime.now(_zone()).date()
    for n, r in enumerate(rows, start=2):
        try:
            mrn = r.get("mrn", "")
            if not mrn:
                raise ValueError("No MRN")
            ids = linked.get(mrn, set())
            if len(ids) > 1:
                raise ValueError("MRN matches more than one patient")
            group = (r.get("group") or default_group).lower()
            if group not in ("enrolled", "comparison"):
                raise ValueError(f"group '{group}' should be enrolled or comparison")
            patient = patients.get(next(iter(ids))) if ids else created.get(mrn)
            if not patient:
                name, age = r.get("name", ""), _num(r, "age", 18, 110)
                if not name or age is None:
                    raise ValueError("New MRN: add name and age to create the patient")
                patient = Patient(id=f"imp_{uuid.uuid4().hex[:20]}", clinic_id=clinic, full_name=name[:160], age=int(age),
                                  phone_e164=r.get("phone", "")[:24], assigned_clinician_id=admin["clinician_id"],
                                  tags=["Imported"], is_active=group == "enrolled", enrollment=group,
                                  preferred_language="es" if r.get("language", "").lower().startswith("es") else "en")
                created[mrn] = patient
                counts["patients_new"] += 1
                if not preview:
                    db.add(patient)
                    await db.flush()
                    await db.execute(pg_insert(PatientExternalId).values(clinic_id=clinic, system="mrn", value=mrn,
                                                                         patient_id=patient.id).on_conflict_do_nothing())
            elif patient.id not in matched_ids and mrn not in created:
                matched_ids.add(patient.id)
                counts["patients_matched"] += 1
            if not r.get("date"):
                continue  # a patient-only row
            day = parse_day(r["date"])
            if day > today:
                raise ValueError("The date can't be in the future")
            at = datetime.combine(day, time(12), _zone())
            sys_, dia = _num(r, "systolic", 60, 260), _num(r, "diastolic", 30, 160)
            if (sys_ is None) != (dia is None):
                raise ValueError("Give both systolic and diastolic")
            items = []
            if sys_ is not None:
                if sys_ <= dia:
                    raise ValueError("Systolic must be above diastolic")
                items.append(("office_blood_pressure", {"kind": "office_blood_pressure", "systolic": sys_, "diastolic": dia,
                                                        "setting": "office"}, "office_bp"))
            weight = _num(r, "weight", 50, 800)
            if weight is not None:
                items.append(("weight", {"kind": "weight", "weight": weight, "unit": r.get("weight_unit") or "lb", "setting": "office"}, "weight"))
            for column, code in [*LAB_COLUMNS.items(), *((k, k[6:]) for k in r if k.startswith("loinc_"))]:
                if code not in MARKERS:
                    raise ValueError(f"LOINC {code} isn't a lab Herald tracks")
                value = _num(r, column, 0, 100000)
                if value is not None and not any(i[0] == code for i in items):
                    items.append((code, value, "labs"))
            for column in [k for k in r if k.startswith("score_") and r[k] != ""]:
                items.append((f"assessment:{column[6:]}", _num(r, column, 0, 100), "assessments"))
            if not items:
                raise ValueError("Nothing to import on this row (BP, weight, a lab or a questionnaire score)")
            for kind, value, counter in items:
                if (patient.id, kind, day) in seen:
                    continue
                seen.add((patient.id, kind, day))
                counts[counter] += 1
                if counter == "assessments":
                    from assessments import _score_from_total, file_result, get_form
                    form = await get_form(db, clinic, kind.split(":", 1)[1])
                    _score_from_total(form, value)  # raises ValueError if out of the form's range
                    if not preview:
                        async with db.begin_nested():
                            await file_result(db, admin, patient, form, completed_on=day, total=value,
                                              note=f"Imported from {file.filename or 'file'}", source="imported")
                    continue
                if preview:
                    continue
                if counter == "labs":
                    m = MARKERS[kind]
                    db.add(LabResult(id=str(uuid.uuid4()), clinic_id=clinic, patient_id=patient.id, code=kind, name=m["name"],
                                     value=value, unit=m["unit"], ref_low=m["range"][0], ref_high=m["range"][1],
                                     flag=_flag(kind, value), collected_at=at, source="import",
                                     source_ref=f"import:{patient.id}:{kind}:{day.isoformat()}", status="final", created_at=_now(),
                                     confirmed_by=admin["clinician_id"]))
                else:
                    db.add(SpotObservation(id=uuid.uuid4().hex, clinic_id=clinic, patient_id=patient.id, measured_at=at,
                                           origin="import", observation=value))
        except ValueError as error:
            skipped.append({"row": n, "reason": str(error)})
        except HTTPException as error:
            skipped.append({"row": n, "reason": str(error.detail)})
    return {"preview": preview, "format": fmt, **counts, "skipped": skipped[:200], "skipped_count": len(skipped), "notes": notes}


# ---------- comparison study ----------

def _change(points: Dict[date, float], months: int):
    """(baseline mean of the first 30 days, follow-up mean of the 30 days ending at the latest reading) when the
    latest reading is at least `months` months after the first; else None."""
    if not points:
        return None
    first, last = min(points), max(points)
    if (last - first).days < months * 30:
        return None
    base = [v for d, v in points.items() if d <= first + timedelta(days=29)]
    follow = [v for d, v in points.items() if d >= last - timedelta(days=29)]
    return mean(base), mean(follow)


@router.get("/api/v1/doctor/study/comparison")
async def comparison(request: Request, setting: str = "office", months: int = 3, db: AsyncSession = Depends(get_db)):
    """Enrolled patients against the clinic's comparison group: systolic change from each patient's own first 30
    days to their latest 30 days, and the share under goal at the latest reading. Office readings by default,
    so both groups are measured the same way. Patients without enough data are counted, not hidden."""
    staff = require_operator(request)
    clinic = staff["clinic_id"]
    if setting not in ("office", "home") or months not in (3, 6, 12):
        raise HTTPException(422, "setting is office or home; months is 3, 6 or 12.")
    patients = (await db.scalars(select(Patient).where(Patient.clinic_id == clinic, (Patient.is_active.is_(True)) |
                                                       (Patient.enrollment == "comparison")))).all()
    goals = await bp_goal_for(db, clinic, patients)
    kind = "office_blood_pressure" if setting == "office" else "blood_pressure"
    obs = (await db.scalars(select(SpotObservation).where(
        SpotObservation.clinic_id == clinic, SpotObservation.patient_id.in_([p.id for p in patients] or [""]),
        SpotObservation.observation["kind"].astext == kind))).all()
    daily: Dict[str, Dict[date, List[tuple]]] = defaultdict(lambda: defaultdict(list))
    for o in obs:
        daily[o.patient_id][o.measured_at.astimezone(_zone()).date()].append((o.observation["systolic"], o.observation["diastolic"]))
    groups = {}
    month_start = datetime.now(_zone()).date().replace(day=1)
    for name in ("enrolled", "comparison"):
        members = [p for p in patients if (p.enrollment or "enrolled") == name and (name == "comparison" or p.is_active)]
        changes, controlled, with_data = [], 0, 0
        trend = defaultdict(list)
        for p in members:
            days = daily.get(p.id, {})
            if not days:
                continue
            with_data += 1
            sys_by_day = {d: mean(v[0] for v in vals) for d, vals in days.items()}
            ch = _change(sys_by_day, months)
            if ch:
                changes.append(round(ch[1] - ch[0], 1))
            last = max(days)
            s = mean(v[0] for v in days[last]); d = mean(v[1] for v in days[last])
            if s < goals[p.id][0] and d < goals[p.id][1]:
                controlled += 1
            for day, v in sys_by_day.items():
                key = day.replace(day=1)
                if key > month_start - timedelta(days=366):
                    trend[key.isoformat()].append(v)
        groups[name] = {
            "patients": len(members), "with_readings": with_data, "no_readings": len(members) - with_data,
            "systolic_change": {"median_mmhg": round(median(changes), 1) if changes else None, "n": len(changes),
                                "dropped_5_or_more": sum(1 for c in changes if c <= -5),
                                "too_short": with_data - len(changes)},
            "under_goal_latest": {"pct": round(100 * controlled / with_data) if with_data else None, "n": with_data},
            "monthly_median_systolic": [{"month": k, "systolic": round(median(v)), "patients_readings": len(v)}
                                        for k, v in sorted(trend.items())],
        }
    return {"setting": setting, "months": months, "groups": groups,
            "note": "Groups were not randomized. Differences can reflect who was enrolled, not only the program."}


@router.get("/api/v1/doctor/study/comparison/patients")
async def comparison_patients(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    rows = (await db.scalars(select(Patient).where(Patient.clinic_id == staff["clinic_id"], Patient.enrollment == "comparison")
                             .order_by(Patient.full_name))).all()
    return {"patients": [{"patient_id": p.id, "name": p.full_name, "age": p.age} for p in rows]}
