from datetime import date, datetime, timezone
from typing import Dict

from sqlalchemy import and_, case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import DailyTriageScore
from queries import CLINIC_COHORT_ROLLUP_SQL
from sleep_coverage import resolve_effective_coverage
from triage_engine import DailyBiometrics, MetricBaseline, score_daily_patient_summary


def build_baselines_dict(row) -> Dict[str, MetricBaseline]:
    mapping = {
        "rhr_bpm": ("rhr_mean", "rhr_std"),
        "hrv_rmssd_ms": ("hrv_mean", "hrv_std"),
        "resp_rate_brpm": ("resp_mean", "resp_std"),
        "skin_temp_delta_c": ("temp_mean", "temp_std"),
        "sleep_efficiency_pct": ("sleep_mean", "sleep_std"),
    }
    baselines: Dict[str, MetricBaseline] = {}
    for metric_key, (mean_col, std_col) in mapping.items():
        mean_val = getattr(row, mean_col)
        if mean_val is not None:
            baselines[metric_key] = MetricBaseline(
                mean=float(mean_val), std=float(getattr(row, std_col) or 0.0)
            )
    return baselines


async def score_clinic_day(
    db: AsyncSession,
    clinic_id: str,
    target_date: date,
    patient_id: str | None = None,
    *,
    patient_ids: set[str] | None = None,
):
    if patient_ids is not None and not patient_ids:
        return {
            "clinic_id": clinic_id,
            "summary_date": target_date,
            "patients_scored": 0,
            "action_required": 0,
        }

    rows = (
        await db.execute(CLINIC_COHORT_ROLLUP_SQL, {"clinic_id": clinic_id, "target_date": target_date})
    ).all()

    scored_count = 0
    action_required_count = 0
    table = DailyTriageScore.__table__

    for row in rows:
        if patient_id is not None and row.patient_id != patient_id:
            continue
        if patient_ids is not None and row.patient_id not in patient_ids:
            continue
        if row.wear_time_hours is None:
            continue

        cov = resolve_effective_coverage(
            provider=row.provider,
            wear_time_hours=row.wear_time_hours,
            total_sleep_minutes=getattr(row, "total_sleep_minutes", None),
        )

        today_bio = DailyBiometrics(
            date=target_date.isoformat(),
            device_source=row.provider,
            rhr_bpm=row.rhr_bpm,
            hrv_rmssd_ms=row.hrv_rmssd_ms,
            resp_rate_brpm=row.resp_rate_brpm,
            spo2_pct=row.spo2_mean_pct,
            skin_temp_delta_c=row.skin_temp_delta_c,
            sleep_efficiency_pct=row.sleep_efficiency_pct,
            wear_time_hours=cov.effective_wear_hours,
        )

        res = score_daily_patient_summary(
            today=today_bio,
            baselines_21d=build_baselines_dict(row),
            prior_strain_streak_days=row.prior_streak_days,
            baseline_days_available=row.baseline_days,
        )

        acute_fired = any(r.startswith("ACUTE GUARDRAIL") for r in res.triggered_reasons)
        if row.high_exertion_prev_day and res.streak_days <= 1 and not acute_fired and res.priority_score >= 75:
            res.priority_score = 68
            res.tier = "WATCH_LIST"
            res.triggered_reasons.insert(0, "Day-1 post-exertion recovery buffer applied")

        headline: str | None = None
        if cov.is_unverified_ow:
            if cov.used_sleep_proxy and res.tier != "INSUFFICIENT_DATA":
                headline = (
                    res.triggered_reasons[0]
                    if res.triggered_reasons
                    else "Within personal 21-day baseline."
                )
                res.triggered_reasons.append(
                    f"Sleep-window coverage verified ({cov.sleep_hours:.1f}h non-nap sleep); "
                    "Open Wearables device wear time is unverified; no qualifying RPM day recorded."
                )
            elif cov.used_sleep_proxy and res.tier == "INSUFFICIENT_DATA":
                res.triggered_reasons.insert(
                    0,
                    f"Calibrating 21-day sleep baseline ({row.baseline_days}/7 qualifying nights); "
                    "device wear time is unverified.",
                )
                res.triggered_reasons.append(
                    "Open Wearables device wear time is unverified; no qualifying RPM day recorded."
                )
            else:
                res.triggered_reasons.append(
                    "Open Wearables device wear time is unverified; no qualifying RPM day recorded."
                )
                if res.tier == "INSUFFICIENT_DATA":
                    res.triggered_reasons.insert(
                        0, "Open Wearables readings received; device wear time is unverified."
                    )

        if headline is None:
            headline = res.triggered_reasons[0] if res.triggered_reasons else "Within personal 21-day baseline."

        initial_call_status = (
            "PENDING_OUTREACH" if res.tier in {"ACTION_REQUIRED", "WATCH_LIST"} else "NONE"
        )

        triage_vals = {
            "patient_id": row.patient_id,
            "clinic_id": clinic_id,
            "summary_date": target_date,
            "priority_score": res.priority_score,
            "tier": res.tier,
            "streak_days": res.streak_days,
            "headline_summary": headline[:300],
            "triggered_reasons": res.triggered_reasons,
            "metric_z_scores": res.metric_z_scores,
            "call_status": initial_call_status,
            "cached_ai_summaries": {},
            "computed_at_utc": datetime.now(timezone.utc),
        }

        upsert_stmt = pg_insert(DailyTriageScore).values(**triage_vals)
        triage_unchanged = and_(
            table.c.priority_score.is_not_distinct_from(upsert_stmt.excluded.priority_score),
            table.c.tier.is_not_distinct_from(upsert_stmt.excluded.tier),
            table.c.streak_days.is_not_distinct_from(upsert_stmt.excluded.streak_days),
            table.c.headline_summary.is_not_distinct_from(upsert_stmt.excluded.headline_summary),
            table.c.triggered_reasons.is_not_distinct_from(upsert_stmt.excluded.triggered_reasons),
            table.c.metric_z_scores.is_not_distinct_from(upsert_stmt.excluded.metric_z_scores),
        )

        update_set = {
            k: upsert_stmt.excluded[k]
            for k in triage_vals
            if k not in ("patient_id", "summary_date", "call_status", "cached_ai_summaries")
        }
        update_set["call_status"] = case(
            (table.c.call_status == "COMPLETED", table.c.call_status),
            else_=upsert_stmt.excluded.call_status,
        )
        update_set["cached_ai_summaries"] = case(
            (triage_unchanged, table.c.cached_ai_summaries),
            else_=upsert_stmt.excluded.cached_ai_summaries,
        )

        upsert_stmt = upsert_stmt.on_conflict_do_update(
            constraint="uq_patient_triage_date",
            set_=update_set,
        )
        await db.execute(upsert_stmt)

        scored_count += 1
        if res.tier == "ACTION_REQUIRED":
            action_required_count += 1

    return {
        "clinic_id": clinic_id,
        "summary_date": target_date,
        "patients_scored": scored_count,
        "action_required": action_required_count,
    }
