"""Readers for standard clinical formats: HL7 v2 (ORU^R01 results, ADT demographics), FHIR R4 (Bundle or a
single resource: Patient, Observation) and C-CDA (Results and Vital Signs sections).

Each reader returns rows in the same shape as the spreadsheet importer (mrn, name, age, date, systolic,
diastolic, weight, loinc_<code>), so every format goes through one set of checks: MRN matching only,
ranges, duplicates, preview. Codes Herald doesn't track are reported, not silently dropped."""
import json
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

import defusedxml.ElementTree as SafeET

from labs import MARKERS

SYSTOLIC, DIASTOLIC, BP_PANEL, WEIGHT = "8480-6", "8462-4", "85354-9", "29463-7"
# Questionnaire total scores sent as results (LOINC) -> Herald library form.
SCORE_FORMS = {"44261-6": "phq9", "55758-7": "phq2", "70274-6": "gad7", "75626-2": "auditc"}
LB_PER = {"kg": 2.20462, "[lb_av]": 1.0, "lb": 1.0, "lbs": 1.0, "g": 0.00220462}


def detect(raw: bytes, filename: str) -> str:
    head = raw[:4096].lstrip(b"\xef\xbb\xbf \r\n\t")
    name = filename.lower()
    if head.startswith(b"MSH|") or name.endswith((".hl7", ".oru")):
        return "hl7v2"
    if head.startswith(b"{"):
        return "fhir"
    if head.startswith(b"<") and b"ClinicalDocument" in raw[:20000]:
        return "ccda"
    if head.startswith(b"%PDF"):
        return "pdf"
    if name.endswith((".xlsx", ".xlsm")) or head.startswith(b"PK"):
        return "xlsx"
    return "csv"


def _age(birth: Optional[date], on: Optional[date] = None) -> str:
    if not birth:
        return ""
    on = on or date.today()
    return str(on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day)))


class Rows:
    """Collects values per (mrn, day) into importer rows, and notes what it couldn't use."""

    def __init__(self):
        self.people: Dict[str, Dict[str, str]] = {}
        self.cells: Dict[Tuple[str, str], Dict[str, str]] = defaultdict(dict)
        self.unused: Dict[str, int] = defaultdict(int)

    def person(self, mrn: str, name: str = "", birth: Optional[date] = None, language: str = ""):
        if mrn:
            p = self.people.setdefault(mrn, {"mrn": mrn})
            if name:
                p["name"] = name
            if birth:
                p["age"] = _age(birth)
            if language:
                p["language"] = language

    def value(self, mrn: str, day: Optional[date], code: str, value, unit: str = ""):
        if not mrn or not day or value in (None, ""):
            self.unused[f"{code or 'no code'} (missing MRN, date or value)"] += 1
            return
        try:
            number = float(value)
        except (TypeError, ValueError):
            self.unused[f"{code} (not a number)"] += 1
            return
        cell = self.cells[(mrn, day.isoformat())]
        if code == SYSTOLIC:
            cell["systolic"] = f"{number:g}"
        elif code == DIASTOLIC:
            cell["diastolic"] = f"{number:g}"
        elif code == WEIGHT:
            factor = LB_PER.get((unit or "lb").lower())
            if factor is None:
                self.unused[f"{code} (unit {unit})"] += 1
                return
            cell["weight"] = f"{round(number * factor, 1):g}"
        elif code in SCORE_FORMS:
            cell[f"score_{SCORE_FORMS[code]}"] = f"{number:g}"
        elif code in MARKERS:
            cell[f"loinc_{code}"] = f"{number:g}"
        else:
            self.unused[code] += 1

    def rows(self) -> List[Dict[str, str]]:
        out = [dict(p) for mrn, p in self.people.items() if not any(k[0] == mrn for k in self.cells)]
        for (mrn, day), cell in sorted(self.cells.items()):
            out.append({**self.people.get(mrn, {"mrn": mrn}), "date": day, **cell})
        return out

    def notes(self) -> List[str]:
        return [f"{code}: {n} value{'s' if n != 1 else ''} not imported" for code, n in sorted(self.unused.items())]


# ---------- HL7 v2 ----------

def _hl7_date(text: str) -> Optional[date]:
    digits = re.sub(r"\D", "", text or "")[:8]
    try:
        return datetime.strptime(digits, "%Y%m%d").date() if len(digits) == 8 else None
    except ValueError:
        return None


def read_hl7v2(raw: bytes) -> Rows:
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\r").replace("\n", "\r")
    out, mrn, obr_day = Rows(), "", None
    field_sep, comp = "|", "^"
    for segment in filter(None, (s.strip() for s in text.split("\r"))):
        if segment.startswith("MSH"):
            field_sep, comp = segment[3], (segment[4] if len(segment) > 4 else "^")
            mrn, obr_day = "", None
            continue
        f = segment.split(field_sep)
        kind = f[0]
        if kind == "PID":
            ids = f[3].split("~") if len(f) > 3 else []
            # Prefer an identifier typed MR (medical record number); else the first one.
            chosen = next((i for i in ids if len(i.split(comp)) > 4 and i.split(comp)[4] == "MR"), ids[0] if ids else "")
            mrn = chosen.split(comp)[0].strip()
            name = f[5].split(comp) if len(f) > 5 else []
            full = " ".join(x for x in (name[1] if len(name) > 1 else "", name[0] if name else "") if x).strip()
            lang = (f[15].split(comp)[0].lower() if len(f) > 15 else "")
            out.person(mrn, full.title(), _hl7_date(f[7] if len(f) > 7 else ""), "es" if lang.startswith(("es", "spa")) else "")
        elif kind == "OBR":
            obr_day = _hl7_date(f[7] if len(f) > 7 else "")
        elif kind == "OBX":
            ident = f[3].split(comp) if len(f) > 3 else [""]
            code = ident[0].strip()
            if len(ident) > 2 and ident[2] not in ("LN", "LOINC") and len(ident) > 5 and ident[5] in ("LN", "LOINC"):
                code = ident[3].strip()  # alternate identifier is LOINC
            status = f[11].strip() if len(f) > 11 else "F"
            if status not in ("F", "C", ""):
                out.unused[f"{code} (result status {status}, not final)"] += 1
                continue
            day = _hl7_date(f[14] if len(f) > 14 else "") or obr_day
            unit = f[6].split(comp)[0] if len(f) > 6 else ""
            out.value(mrn, day, code, f[5].strip() if len(f) > 5 else "", unit)
    return out


# ---------- FHIR R4 ----------

def _fhir_date(text: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat((text or "")[:10]) if text else None
    except ValueError:
        return None


def _loinc(concept: dict) -> str:
    for c in (concept or {}).get("coding", []):
        if "loinc.org" in (c.get("system") or ""):
            return c.get("code", "")
    return ""


def read_fhir(raw: bytes) -> Rows:
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("The FHIR file isn't valid JSON.") from error
    resources = [e.get("resource", {}) for e in doc.get("entry", [])] if doc.get("resourceType") == "Bundle" else [doc]
    out, mrn_by_ref = Rows(), {}
    for r in resources:
        if r.get("resourceType") != "Patient":
            continue
        ids = r.get("identifier", [])
        mr = next((i for i in ids if any(c.get("code") == "MR" for c in (i.get("type") or {}).get("coding", []))), ids[0] if ids else {})
        mrn = mr.get("value", "")
        name = (r.get("name") or [{}])[0]
        full = name.get("text") or " ".join((name.get("given") or []) + [name.get("family", "")]).strip()
        lang = next((c.get("code", "") for comm in r.get("communication", []) for c in (comm.get("language") or {}).get("coding", [])), "")
        out.person(mrn, full, _fhir_date(r.get("birthDate")), "es" if lang.lower().startswith("es") else "")
        for ref in (f"Patient/{r.get('id')}", f"urn:uuid:{r.get('id')}"):
            mrn_by_ref[ref] = mrn
    for r in resources:
        if r.get("resourceType") != "Observation":
            continue
        if r.get("status") not in ("final", "amended", "corrected", None):
            out.unused[f"{_loinc(r.get('code'))} (status {r.get('status')})"] += 1
            continue
        mrn = mrn_by_ref.get((r.get("subject") or {}).get("reference", ""), "")
        day = _fhir_date(r.get("effectiveDateTime") or (r.get("effectivePeriod") or {}).get("start"))
        code = _loinc(r.get("code"))
        if code == BP_PANEL or r.get("component"):
            for c in r.get("component", []):
                q = c.get("valueQuantity") or {}
                out.value(mrn, day, _loinc(c.get("code")), q.get("value"), q.get("unit") or q.get("code", ""))
            continue
        q = r.get("valueQuantity") or {}
        out.value(mrn, day, code, q.get("value"), q.get("code") or q.get("unit", ""))
    return out


# ---------- C-CDA ----------

NS = {"h": "urn:hl7-org:v3", "xsi": "http://www.w3.org/2001/XMLSchema-instance"}


def _cda_date(el) -> Optional[date]:
    if el is None:
        return None
    value = el.get("value") or (el.find("h:low", NS).get("value") if el.find("h:low", NS) is not None else "")
    return _hl7_date(value or "")


def read_ccda(raw: bytes) -> Rows:
    try:
        root = SafeET.fromstring(raw)
    except Exception as error:  # defusedxml refuses entities and DTDs; any parse error is a bad file
        raise ValueError("The C-CDA file isn't valid XML (or uses XML features Herald refuses).") from error
    out = Rows()
    role = root.find(".//h:recordTarget/h:patientRole", NS)
    if role is None:
        raise ValueError("No patient (recordTarget) in this C-CDA document.")
    ids = role.findall("h:id", NS)
    # The MRN is the id with an extension; prefer one that isn't an SSN (2.16.840.1.113883.4.1).
    mrn_el = next((i for i in ids if i.get("extension") and i.get("root") != "2.16.840.1.113883.4.1"), None)
    mrn = mrn_el.get("extension", "") if mrn_el is not None else ""
    pat = role.find("h:patient", NS)
    name_el = pat.find("h:name", NS) if pat is not None else None
    full = " ".join(t.strip() for t in ([g.text or "" for g in name_el.findall("h:given", NS)] +
                                         [(name_el.findtext("h:family", "", NS))]) if t.strip()) if name_el is not None else ""
    lang = pat.find("h:languageCommunication/h:languageCode", NS) if pat is not None else None
    out.person(mrn, full, _cda_date(pat.find("h:birthTime", NS)) if pat is not None else None,
               "es" if lang is not None and (lang.get("code") or "").lower().startswith("es") else "")
    for section in root.iter(f"{{{NS['h']}}}section"):
        code = section.find("h:code", NS)
        if code is None or code.get("code") not in ("30954-2", "8716-3"):  # Results, Vital signs
            continue
        for obs in section.iter(f"{{{NS['h']}}}observation"):
            c = obs.find("h:code", NS)
            value = obs.find("h:value", NS)
            if c is None or value is None:
                continue
            status = obs.find("h:statusCode", NS)
            if status is not None and status.get("code") not in ("completed", None):
                out.unused[f"{c.get('code')} (status {status.get('code')})"] += 1
                continue
            loinc = c.get("code", "") if c.get("codeSystem") in ("2.16.840.1.113883.6.1", None) else ""
            out.value(mrn, _cda_date(obs.find("h:effectiveTime", NS)), loinc, value.get("value"), value.get("unit", ""))
    return out


READERS = {"hl7v2": read_hl7v2, "fhir": read_fhir, "ccda": read_ccda}
