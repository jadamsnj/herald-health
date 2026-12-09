"""Read attributable Open Wearables records. Priority-merged summaries omit metric donors."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Source(BaseModel):
    provider: str = Field(min_length=1, max_length=37)
    source: str | None = None
    device: str | None = None
    device_id: str | None = None
    device_type: str | None = None

    def identity(self):
        identity = (self.provider, self.source, self.device, self.device_id)
        return (*identity, self.device_type) if self.device_type else identity


class Summary(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    date: date
    source: Source
    resting_heart_rate_bpm: float | None = Field(None, gt=0, le=300)
    avg_hrv_sdnn_ms: float | None = Field(None, ge=0, le=1000)
    avg_hrv_rmssd_ms: float | None = Field(None, ge=0, le=1000)
    avg_spo2_percent: float | None = Field(None, ge=0, le=100)
    avg_respiratory_rate: float | None = Field(None, gt=0, le=100)
    duration_minutes: int | None = Field(None, ge=0, le=1440)
    efficiency_percent: float | None = Field(None, ge=0, le=100)
    methods: dict[str, str] = Field(default_factory=dict)


SERIES = {
    "resting_heart_rate": ("resting_heart_rate_bpm", "bpm"),
    "heart_rate_variability_rmssd": ("avg_hrv_rmssd_ms", "ms"),
    "heart_rate_variability_sdnn": ("avg_hrv_sdnn_ms", "ms"),
    "oxygen_saturation": ("avg_spo2_percent", "percent"),
    "respiratory_rate": ("avg_respiratory_rate", "brpm"),
}


class Period(BaseModel):
    timestamp: AwareDatetime
    period_end: AwareDatetime
    zone_offset: str | None = None
    type: str
    value: float = Field(allow_inf_nan=False)
    unit: str
    source: Source
    computed_by: str | None = None


class Sleep(BaseModel):
    id: UUID
    start_time: AwareDatetime
    end_time: AwareDatetime
    zone_offset: str | None = None
    sleep_duration_seconds: int | None = Field(None, ge=0, le=86400)
    efficiency_percent: float | None = Field(None, ge=0, le=100)
    is_nap: bool
    source: Source


class Component(BaseModel):
    value: float | None = Field(None, allow_inf_nan=False)


class Recovery(BaseModel):
    id: UUID
    category: Literal["recovery"]
    provider: Literal["whoop"]
    recorded_at: AwareDatetime
    zone_offset: str | None = None
    source: Source | None = None
    components: dict[str, Component] | None = None


def local_day(instant, offset):
    # OW stores instants in UTC and separately records the provider's original offset.
    tz = datetime.fromisoformat("2000-01-01T00:00:00" + (offset or "Z")).tzinfo
    if tz is None:
        raise ValueError("Missing timezone in source offset")
    return instant.astimezone(tz).date()


async def pages(client, path, params, *, offset_pages=False):
    seen = set()
    for _ in range(100):
        response = await client.get(path, params=params)
        response.raise_for_status()
        data = response.json()
        rows, pagination = data["data"], data["pagination"]
        if not isinstance(rows, list):
            raise ValueError("Invalid observation page")
        for row in rows:
            yield row
        if not pagination["has_more"]:
            return
        if offset_pages:
            if not rows:
                raise ValueError("Empty page before end of observations")
            params = {**params, "offset": params.get("offset", 0) + len(rows)}
        else:
            cursor = pagination.get("next_cursor")
            if not cursor or cursor in seen:
                raise ValueError("Invalid observation cursor")
            seen.add(cursor)
            params = {**params, "cursor": cursor}
    raise ValueError("Observation pagination limit exceeded")


async def fetch_observations(client, user_id, providers, start, end):
    root = f"/api/v1/users/{user_id}"
    values = defaultdict(dict)
    methods = defaultdict(dict)
    sources = {}

    def put(day, source, field, value, method):
        if start <= day <= end and value is not None:
            key = (day, source.identity())
            if field in values[key]:
                raise ValueError("Ambiguous observation for one source, metric, and date")
            values[key][field] = value
            methods[key][field] = method
            sources[key] = source

    # Event queries select UTC instants. Include nights crossing either edge, then filter by local wake date.
    events_range = {"start_date": (start - timedelta(days=2)).isoformat(),
                    "end_date": (end + timedelta(days=1)).isoformat(), "limit": 100}
    for provider in sorted(providers):
        params = {"start_time": start.isoformat(), "end_time": end.isoformat(), "limit": 100,
                  "resolution": "1day", "source_selection": "all", "provider": provider, "types": list(SERIES)}
        async for raw in pages(client, root + "/timeseries", params):
            row = Period.model_validate(raw)
            if row.source.provider != provider or row.type not in SERIES:
                raise ValueError("Unexpected provider or series")
            field, unit = SERIES[row.type]
            if row.unit != unit or not timedelta(hours=22) <= row.period_end - row.timestamp <= timedelta(hours=26):
                raise ValueError("Invalid unit or daily period")
            day = local_day(row.timestamp, row.zone_offset)
            put(day, row.source, field, row.value, "daily_period:" + (row.computed_by or "unspecified"))

        # Never attribute sleep physiology from /summaries/sleep: it can borrow another device's samples.
        sleep_params = {**events_range, "provider": provider, "source_selection": "all", "is_nap": "false"}
        sessions = defaultdict(dict)
        async for raw in pages(client, root + "/events/sleep", sleep_params):
            sleep = Sleep.model_validate(raw)
            if sleep.source.provider != provider or sleep.end_time <= sleep.start_time:
                raise ValueError("Unexpected sleep source or interval")
            if not sleep.is_nap:
                day = local_day(sleep.end_time, sleep.zone_offset)
                sessions[(day, sleep.source.identity())][sleep.id] = sleep
        for (day, _), grouped in sessions.items():
            ordered = sorted(grouped.values(), key=lambda item: item.start_time)
            if any(a.end_time > b.start_time for a, b in zip(ordered, ordered[1:])):
                continue  # Overlapping sessions cannot be safely summed.
            if all(item.sleep_duration_seconds is not None for item in ordered):
                minutes = sum(item.sleep_duration_seconds for item in ordered) // 60
                put(day, ordered[0].source, "duration_minutes", minutes, "main_sleep_sessions")
            if len(ordered) == 1:
                put(day, ordered[0].source, "efficiency_percent", ordered[0].efficiency_percent, "main_sleep_session")

        if provider == "whoop":
            # Linked WHOOP recoveries are session aggregates. They may be absent from period reads.
            scores = {}
            params = {**events_range, "provider": provider, "category": "recovery"}
            async for raw in pages(client, root + "/health-scores", params, offset_pages=True):
                score = Recovery.model_validate(raw)
                source = score.source or Source(provider=provider)
                if source.provider != provider:
                    raise ValueError("Unexpected recovery source")
                day = local_day(score.recorded_at, score.zone_offset)
                key = (day, source.identity())
                if key not in scores or (score.recorded_at, score.id) < (scores[key].recorded_at, scores[key].id):
                    scores[key] = score
            for (day, identity), score in scores.items():
                for component, field in (("resting_heart_rate", "resting_heart_rate_bpm"),
                                         ("hrv_rmssd_milli", "avg_hrv_rmssd_ms"),
                                         ("spo2_percentage", "avg_spo2_percent")):
                    entry = (score.components or {}).get(component)
                    value = entry.value if entry else None
                    if field not in values.get((day, identity), {}):
                        put(day, score.source or Source(provider=provider), field, value, "whoop_recovery_score")
    summaries = [Summary(date=key[0], source=sources[key], methods=methods[key], **fields)
                 for key, fields in values.items()]
    # When a day has no established source, a series/recovery record precedes a sleep-only record.
    # Sort ties deterministically across pages. Existing projections and clinic preferences win on replay.
    def order(row):
        vitals = sum(getattr(row, field) is not None for field, _ in SERIES.values())
        return row.date, -vitals, tuple(part or "" for part in row.source.identity())
    return sorted(summaries, key=order)
