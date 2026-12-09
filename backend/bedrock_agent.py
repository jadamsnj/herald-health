import asyncio
import json
import os
import re
from datetime import date
from typing import Any, Dict, List, Literal, Optional

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

AWS_REGION = os.getenv("AWS_REGION", "us-east-2")
FAST_FILTER_MODEL_ID = os.getenv("BEDROCK_FILTER_MODEL_ID", "")
SUMMARY_MODEL_ID = os.getenv("BEDROCK_SUMMARY_MODEL_ID", "")

REDACTED_PROMPT_KEYS = {
    "full_name",
    "phone_e164",
    "patient_id",
    "assigned_clinician_id",
    "device_id",
}


class CohortFilterSpec(BaseModel):
    tiers: Optional[List[Literal["ACTION_REQUIRED", "WATCH_LIST", "STABLE", "INSUFFICIENT_DATA", "MISSING_SYNC", "UNSCORED"]]] = None
    min_priority_score: Optional[int] = Field(default=None, ge=0, le=100)
    min_streak_days: Optional[int] = Field(default=None, ge=0, le=30)
    min_age: Optional[int] = Field(default=None, ge=0, le=120)
    max_age: Optional[int] = Field(default=None, ge=0, le=120)
    providers: Optional[List[str]] = None
    cohort_tag: Optional[str] = None
    call_status: Optional[Literal["PENDING_OUTREACH", "COMPLETED", "NONE"]] = None
    min_rhr_bpm: Optional[float] = None
    max_hrv_rmssd_ms: Optional[float] = None
    min_resp_rate_brpm: Optional[float] = None
    max_spo2_pct: Optional[float] = None
    must_have_symptom: Optional[str] = None
    exclude_lifestyle_tag: Optional[str] = None
    min_rpm_tx_days_30d: Optional[int] = None
    min_rpm_call_mins: Optional[int] = None
    max_rpm_call_mins: Optional[int] = None
    sort_by: Literal["priority_score", "rhr_bpm", "hrv_rmssd_ms", "resp_rate_brpm", "interactive_minutes_month"] = "priority_score"
    sort_desc: bool = True


FILTER_TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "apply_cohort_filter",
                "description": "Translates a physician's natural-language patient search into structured database filter fields.",
                "inputSchema": {"json": CohortFilterSpec.model_json_schema()},
            }
        }
    ],
    "toolChoice": {"tool": {"name": "apply_cohort_filter"}},
}

CDS_SUMMARY_SYSTEM_PROMPT = """You are a Clinical Decision Support (CDS) data summarization assistant for physicians.
STRICT REGULATORY & ACCURACY RULES:
1. NEVER diagnose diseases, prescribe treatments, or recommend medication changes.
2. ONLY cite exact numbers, baseline means, standard deviations (SD), and dates present in the provided JSON.
3. Explicitly connect objective wearable deviations with patient-logged subjective inputs (symptoms, alcohol, workouts).
4. Enable independent clinician review by showing today-vs-21d-baseline values alongside every observation."""


def model_credentials_configured():
    from hipaa import phi_to_cloud_ai_allowed
    # Without an AWS BAA, patient data stays on the offline paths in production.
    return phi_to_cloud_ai_allowed() and any(os.getenv(name) for name in (
        "AWS_PROFILE", "AWS_ACCESS_KEY_ID", "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
        "AWS_CONTAINER_CREDENTIALS_FULL_URI", "AWS_WEB_IDENTITY_TOKEN_FILE",
    ))


def _get_bedrock_client():
    return boto3.client(
        "bedrock-runtime",
        region_name=AWS_REGION,
        config=Config(retries={"max_attempts": 2, "mode": "standard"}, read_timeout=20),
    )


def _close_client(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        close()


def _sanitize_prompt_context(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sanitize_prompt_context(v) for k, v in value.items() if k not in REDACTED_PROMPT_KEYS}
    if isinstance(value, list):
        return [_sanitize_prompt_context(item) for item in value]
    return value


def _offline_parse_nl_query(nl_query: str) -> CohortFilterSpec:
    q = nl_query.lower()
    spec = CohortFilterSpec()
    if "action required" in q or "critical" in q:
        spec.tiers = ["ACTION_REQUIRED"]
    elif "watch" in q:
        spec.tiers = ["WATCH_LIST"]
    elif "flagged" in q:
        spec.tiers = ["ACTION_REQUIRED", "WATCH_LIST"]
    age_match = re.search(r"\b(?:aged?\s+over|older than|patients?\s+over|^over)\s+(\d+)\b", q)
    if age_match:
        spec.min_age = int(age_match.group(1)) + 1
    streak_match = re.search(r"(\d+)\+?[-\s]*days?\s+(?:of\s+)?(?:drift|strain|streak)", q)
    if streak_match:
        spec.min_streak_days = int(streak_match.group(1))
    if "no alcohol" in q or "without alcohol" in q:
        spec.exclude_lifestyle_tag = "alcohol"
    if "outreach" in q or "need a call" in q or "pending" in q:
        spec.call_status = "PENDING_OUTREACH"
        spec.tiers = spec.tiers or ["ACTION_REQUIRED", "WATCH_LIST"]
    if "99457" in q:
        spec.min_rpm_call_mins = 20
    elif "99470" in q or "billing" in q:
        spec.min_rpm_call_mins = 10
        spec.max_rpm_call_mins = 19
    return spec


def _offline_format_summary(ctx: Dict[str, Any], style: str) -> str:
    p = ctx["patient"]
    empty_input = "None reported" if p.get("checkin_received") else "No check-in recorded"
    symptoms = ", ".join(p.get("symptoms") or []) or empty_input
    lifestyle = ", ".join(p.get("lifestyle_tags") or []) or empty_input
    note = p.get("checkin_note") or "No free-text note logged."

    if p["tier"] in {"MISSING_SYNC", "UNSCORED", "INSUFFICIENT_DATA"}:
        header = "Objective" if style == "soap" else "Trajectory"
        reason = {
            "MISSING_SYNC": "No wearable summary was received.",
            "UNSCORED": "Wearable data was received and is awaiting scoring.",
            "INSUFFICIENT_DATA": p.get("headline_summary") or "Insufficient data to calculate a priority score.",
        }[p["tier"]]
        return (
            f"**{header} ({ctx['summary_date']}):** {reason}\n\n"
            f"**Patient inputs:** Symptoms: {symptoms}. Lifestyle: {lifestyle}. {note}"
        )

    p = {key: "unavailable" if value is None else value for key, value in p.items()}
    if style == "soap":
        return (
            f"**Subjective (Patient Check-Ins):** Symptoms: {symptoms}. Lifestyle tags: {lifestyle}. Note: \"{note}\"\n\n"
            f"**Objective (Wearable vs. 21d Baseline — {ctx['summary_date']}):** "
            f"Priority Score {p['priority_score']}/100 ({p['tier']}, {p['streak_days']}d streak). "
            f"RHR {p['rhr_bpm']} bpm (21d mean {p['rhr_mean']}), "
            f"HRV {p['hrv_rmssd_ms']} ms (21d mean {p['hrv_mean']}), "
            f"Resp {p['resp_rate_brpm']} brpm (21d mean {p['resp_mean']}), "
            f"SpO2 {p['spo2_mean_pct']}%.\n\n"
            f"**Clinical Review Prompts:** (1) Verify onset/progression of logged symptoms ({symptoms}). "
            f"(2) Confirm hydration, recent exertion recovery, and whether in-clinic evaluation is warranted."
        )
    return (
        f"- **Trajectory:** Score {p['priority_score']}/100 ({p['tier']}, {p['streak_days']}d drift) — "
        f"RHR {p['rhr_bpm']} vs {p['rhr_mean']} bpm; HRV {p['hrv_rmssd_ms']} vs {p['hrv_mean']} ms.\n"
        f"- **Patient Inputs:** Symptoms [{symptoms}] | Lifestyle [{lifestyle}].\n"
        f"- **RPM & Outreach:** Status `{p['call_status']}` | {p['transmitted_days_30d']} tx days, "
        f"{p['interactive_minutes_month']} call mins logged this month."
    )


def _invoke_filter_tool_sync(nl_query: str, target_date: date) -> CohortFilterSpec:
    if not model_credentials_configured() or not FAST_FILTER_MODEL_ID:
        return _offline_parse_nl_query(nl_query)
    client = None
    try:
        client = _get_bedrock_client()
        response = client.converse(
            modelId=FAST_FILTER_MODEL_ID,
            system=[{
                "text": (
                    f"Today's clinical digest date is {target_date.isoformat()}. "
                    "Map the clinician's request strictly into apply_cohort_filter."
                )
            }],
            messages=[{"role": "user", "content": [{"text": nl_query}]}],
            toolConfig=FILTER_TOOL_CONFIG,
            inferenceConfig={"temperature": 0.0, "maxTokens": 500},
        )
        for block in response.get("output", {}).get("message", {}).get("content") or []:
            if isinstance(block, dict) and "toolUse" in block and block["toolUse"].get("name") == "apply_cohort_filter":
                return CohortFilterSpec.model_validate(block["toolUse"].get("input") or {})
    except (NoCredentialsError, ClientError, BotoCoreError, ValidationError, KeyError, IndexError, TypeError):
        return _offline_parse_nl_query(nl_query)
    finally:
        if client is not None:
            _close_client(client)
    return CohortFilterSpec()


async def parse_nl_cohort_query(nl_query: str, target_date: date) -> CohortFilterSpec:
    return await asyncio.to_thread(_invoke_filter_tool_sync, nl_query, target_date)


def _invoke_summary_sync(patient_context: Dict[str, Any], style: str, require_model: bool = False) -> str:
    if not model_credentials_configured() or not SUMMARY_MODEL_ID:
        if require_model:
            raise RuntimeError("Bedrock summary model is not configured")
        return _offline_format_summary(patient_context, style)

    if style == "soap":
        fmt = (
            "Format output strictly with these 3 bold headers:\n"
            "**Subjective (Patient Check-Ins):**\n"
            "**Objective (Wearable vs. 21d Baseline):**\n"
            "**Clinical Review Prompts:**"
        )
    else:
        fmt = (
            "Format output as a **15-Second Executive Brief** with 3 concise bullets: "
            "(1) Trajectory & Streak, (2) Subjective Context, (3) RPM/Outreach Status."
        )

    minimized_ctx = _sanitize_prompt_context(patient_context)
    client = None
    try:
        client = _get_bedrock_client()
        response = client.converse(
            modelId=SUMMARY_MODEL_ID,
            system=[{"text": CDS_SUMMARY_SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": [{"text": f"{fmt}\n\nJSON:\n{json.dumps(minimized_ctx, default=str)}"}]}],
            inferenceConfig={"temperature": 0.1, "maxTokens": 450},
        )
        contents = response.get("output", {}).get("message", {}).get("content") or []
        text_blocks = [
            block["text"].strip()
            for block in contents
            if isinstance(block, dict) and isinstance(block.get("text"), str) and block["text"].strip()
        ]
        if not text_blocks:
            raise ValueError("Bedrock returned no text blocks")
        return "\n\n".join(text_blocks)
    except (NoCredentialsError, ClientError, BotoCoreError, KeyError, IndexError, TypeError, ValueError) as error:
        if require_model:
            raise RuntimeError("Bedrock summary generation failed") from error
        return _offline_format_summary(patient_context, style)
    finally:
        if client is not None:
            _close_client(client)


async def generate_patient_clinical_summary(patient_context: Dict[str, Any], style: str, require_model: bool = False) -> str:
    return await asyncio.to_thread(_invoke_summary_sync, patient_context, style, require_model)
