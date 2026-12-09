"""Open Wearables daily period records used by synthetic integration tests."""
from datetime import date, timedelta


def period(day, source, metric, unit, value):
    start = date.fromisoformat(day)
    return {
        "timestamp": day + "T00:00:00Z", "zone_offset": "+00:00",
        "period_end": (start + timedelta(days=1)).isoformat() + "T00:00:00Z",
        "type": metric, "unit": unit, "value": value, "source": source,
        "computed_by": "provider", "is_daily_total": False,
    }


def sleep_event(day, source, minutes, efficiency=None):
    from uuid import uuid4

    return {
        "id": str(uuid4()), "source": source, "is_nap": False, "is_final": True,
        "start_time": day + "T00:00:00Z", "end_time": day + "T08:00:00Z",
        "zone_offset": "+00:00", "duration_seconds": 28800,
        "sleep_duration_seconds": minutes * 60, "efficiency_percent": efficiency,
    }
