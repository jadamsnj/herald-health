from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class MetricBaseline:
    mean: float
    std: float


@dataclass
class DailyBiometrics:
    date: str
    device_source: str
    rhr_bpm: Optional[float] = None
    hrv_rmssd_ms: Optional[float] = None
    resp_rate_brpm: Optional[float] = None
    spo2_pct: Optional[float] = None
    skin_temp_delta_c: Optional[float] = None
    sleep_efficiency_pct: Optional[float] = None
    wear_time_hours: float = 0.0


@dataclass
class TriageResult:
    priority_score: int
    tier: str
    streak_days: int
    triggered_reasons: List[str] = field(default_factory=list)
    metric_z_scores: Dict[str, float] = field(default_factory=dict)


METRIC_CONFIG = {
    "hrv_rmssd_ms":         (-1, 0.30, 4.0,  "HRV (RMSSD)"),
    "rhr_bpm":              (+1, 0.25, 1.5,  "Resting Heart Rate"),
    "resp_rate_brpm":       (+1, 0.20, 0.5,  "Respiratory Rate"),
    "skin_temp_delta_c":    (+1, 0.15, 0.15, "Skin Temperature"),
    "sleep_efficiency_pct": (-1, 0.10, 4.0,  "Sleep Efficiency"),
}

MAX_Z_CAP = 3.5
BASE_MAX_POINTS = 65.0


def compute_directional_z(
    value: float, baseline: MetricBaseline, direction: int, std_floor: float
) -> float:
    effective_std = max(baseline.std, std_floor)
    raw_z = direction * ((value - baseline.mean) / effective_std)
    return round(min(MAX_Z_CAP, max(0.0, raw_z)), 2)


def score_daily_patient_summary(
    today: DailyBiometrics,
    baselines_21d: Dict[str, MetricBaseline],
    prior_strain_streak_days: int = 0,
    baseline_days_available: int = 21,
) -> TriageResult:
    acute_reasons = []
    guardrail_floor = 0
    if today.spo2_pct is not None and today.spo2_pct < 90.0:
        guardrail_floor = max(guardrail_floor, 90)
        acute_reasons.insert(0, f"ACUTE GUARDRAIL: Mean SpO2 measured at {today.spo2_pct:.1f}% (<90%)")

    rhr_base = baselines_21d.get("rhr_bpm")
    if today.rhr_bpm is not None:
        if today.rhr_bpm >= 105.0 or (rhr_base and (today.rhr_bpm - rhr_base.mean) >= 15.0):
            guardrail_floor = max(guardrail_floor, 85)
            acute_reasons.insert(0, f"ACUTE GUARDRAIL: Resting HR spiked to {today.rhr_bpm:.0f} bpm")

    if today.resp_rate_brpm is not None and today.resp_rate_brpm >= 24.0:
        guardrail_floor = max(guardrail_floor, 88)
        acute_reasons.insert(0, f"ACUTE GUARDRAIL: Respiratory rate elevated at {today.resp_rate_brpm:.1f} brpm")

    if baseline_days_available < 7 or today.wear_time_hours < 4.0:
        if guardrail_floor:
            return TriageResult(guardrail_floor, "ACTION_REQUIRED", prior_strain_streak_days, acute_reasons + ["Wear time or calibration history is insufficient; confirm the reading clinically."])
        return TriageResult(
            priority_score=0,
            tier="INSUFFICIENT_DATA",
            streak_days=prior_strain_streak_days,
            triggered_reasons=["Insufficient calibration history (<7d) or wear time (<4h)"],
        )

    z_scores: Dict[str, float] = {}
    reasons: List[str] = list(acute_reasons)
    weighted_z_sum = 0.0
    active_weight_sum = 0.0

    for key, (direction, weight, std_floor, label) in METRIC_CONFIG.items():
        val = getattr(today, key)
        base = baselines_21d.get(key)
        if val is None or base is None:
            continue

        z = compute_directional_z(val, base, direction, std_floor)
        z_scores[key] = z
        weighted_z_sum += z * weight
        active_weight_sum += weight

        if z >= 1.5:
            delta = val - base.mean
            sign = "+" if delta > 0 else ""
            reasons.append(f"{label} shifted {sign}{delta:.1f} vs 21d baseline ({z:.1f} SD)")

    if active_weight_sum == 0:
        if guardrail_floor:
            return TriageResult(guardrail_floor, "ACTION_REQUIRED", prior_strain_streak_days, acute_reasons)
        return TriageResult(0, "INSUFFICIENT_DATA", prior_strain_streak_days, ["No valid metrics synced"])

    normalized_z = weighted_z_sum / active_weight_sum
    base_points = (normalized_z / MAX_Z_CAP) * BASE_MAX_POINTS

    is_strained_today = normalized_z >= 1.15
    current_streak = (prior_strain_streak_days + 1) if is_strained_today else 0

    if current_streak >= 3:
        streak_multiplier = 1.35
        reasons.append(f"Sustained physiological drift for {current_streak} consecutive days")
    elif current_streak == 2:
        streak_multiplier = 1.15
    else:
        streak_multiplier = 1.0

    synergy_bonus = 0.0
    autonomic_hit = z_scores.get("hrv_rmssd_ms", 0) >= 1.25 and z_scores.get("rhr_bpm", 0) >= 1.25
    systemic_hit = z_scores.get("resp_rate_brpm", 0) >= 1.5 or z_scores.get("skin_temp_delta_c", 0) >= 1.5
    if autonomic_hit and systemic_hit:
        synergy_bonus = 12.0
        reasons.append("Concordant autonomic suppression + elevated respiratory/thermal marker")

    raw_score = (base_points * streak_multiplier) + synergy_bonus
    final_score = int(min(100, max(guardrail_floor, round(raw_score))))

    if final_score >= 75:
        tier = "ACTION_REQUIRED"
    elif final_score >= 40:
        tier = "WATCH_LIST"
    else:
        tier = "STABLE"

    return TriageResult(
        priority_score=final_score,
        tier=tier,
        streak_days=current_streak,
        triggered_reasons=reasons,
        metric_z_scores=z_scores,
    )


def evaluate_rpm_codes_2026(
    fda_cleared: bool, tx_days_30d: int, care_minutes_month: int
) -> Dict[str, Optional[object]]:
    device_code = None
    if fda_cleared:
        if tx_days_30d >= 16:
            device_code = "CPT_99454"
        elif tx_days_30d >= 2:
            device_code = "CPT_99445"

    mgmt_code = None
    if care_minutes_month >= 20:
        mgmt_code = "CPT_99457"
    elif care_minutes_month >= 10:
        mgmt_code = "CPT_99470"

    return {
        "transmitted_days_30d": tx_days_30d,
        "device_supply_code_eligible": device_code,
        "interactive_minutes_month": care_minutes_month,
        "care_mgmt_code_eligible": mgmt_code,
        "minutes_needed_for_99457": max(0, 20 - care_minutes_month),
    }