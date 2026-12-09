"""Evaluate non-nap overnight sleep as a drift-scoring coverage proxy for cloud wearables."""
from dataclasses import dataclass
import os
from typing import Optional, Set

DEFAULT_OW_SLEEP_PROVIDERS = "oura,whoop,garmin"
DEFAULT_MIN_SLEEP_MINUTES = 240  # 4.0 hours of non-nap sleep


@dataclass(frozen=True)
class CoverageDecision:
    effective_wear_hours: float
    used_sleep_proxy: bool
    is_unverified_ow: bool
    provider_allowlisted: bool
    sleep_hours: float


def configured_ow_sleep_providers() -> Set[str]:
    raw = os.getenv("WINSLOW_OW_SLEEP_COVERAGE_PROVIDERS", DEFAULT_OW_SLEEP_PROVIDERS)
    allowed: Set[str] = set()
    for item in raw.split(","):
        slug = item.strip().lower()
        if not slug:
            continue
        allowed.add(slug if slug.startswith("ow:") else f"ow:{slug}")
    return allowed


def configured_min_sleep_minutes() -> int:
    raw = os.getenv("WINSLOW_OW_SLEEP_COVERAGE_MIN_MINUTES", str(DEFAULT_MIN_SLEEP_MINUTES)).strip()
    try:
        return max(60, int(raw))
    except ValueError:
        return DEFAULT_MIN_SLEEP_MINUTES


def resolve_effective_coverage(
    provider: Optional[str],
    wear_time_hours: Optional[float],
    total_sleep_minutes: Optional[int],
) -> CoverageDecision:
    prov = (provider or "").strip().lower()
    explicit_wear = float(wear_time_hours or 0.0)
    sleep_mins = int(total_sleep_minutes or 0)
    sleep_hrs = round(sleep_mins / 60.0, 2)

    if not prov.startswith("ow:") or explicit_wear > 0.0:
        return CoverageDecision(
            effective_wear_hours=explicit_wear,
            used_sleep_proxy=False,
            is_unverified_ow=False,
            provider_allowlisted=False,
            sleep_hours=sleep_hrs,
        )

    allowlisted = prov in configured_ow_sleep_providers()
    min_mins = configured_min_sleep_minutes()

    if allowlisted and sleep_mins >= min_mins:
        return CoverageDecision(
            effective_wear_hours=sleep_hrs,
            used_sleep_proxy=True,
            is_unverified_ow=True,
            provider_allowlisted=True,
            sleep_hours=sleep_hrs,
        )

    return CoverageDecision(
        effective_wear_hours=0.0,
        used_sleep_proxy=False,
        is_unverified_ow=True,
        provider_allowlisted=allowlisted,
        sleep_hours=sleep_hrs,
    )
