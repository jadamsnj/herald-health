import hashlib
import os
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from clinician_sessions import (
    COOKIE_NAME,
    _session_fernet,
    create_staff_session,
    refresh_cognito_session_if_needed,
    require_permission,
    resolve_role_from_groups,
)
from models import ClinicianSession, MonitoringPlanRevision
from plan_coverage import SaveMonitoringPlanPayload, save_plan_revision_with_coverage
import spot_observations
from spot_observations import Observation, Source, import_blood_pressure


async def _async_iter(items):
    for item in items:
        yield item


class BloodPressurePairingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        spot_observations._AGGREGATE_ONLY_RETRIES.clear()
        self.patient = SimpleNamespace(id="pat_01_drift", clinic_id="clinic_sj_sports_med")
        self.event = SimpleNamespace(
            user_id="00000000-0000-0000-0000-000000000001",
            provider="withings",
            start_time=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
            end_time=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc),
        )

    def test_direct_observation_rejects_inverted_or_equal_pressures(self):
        src = Source(provider="withings", device_model="BPM Connect")
        with self.assertRaises(ValidationError):
            Observation(
                event_id="evt_inv",
                kind="blood_pressure",
                measured_at="2026-12-01T12:30:00Z",
                source=src,
                unit="mmHg",
                systolic=80.0,
                diastolic=120.0,
            )

    async def test_import_blood_pressure_pairs_same_source_and_instant(self):
        raw_series = [
            {
                "type": "blood_pressure_systolic",
                "unit": "mmHg",
                "timestamp": "2026-12-01T12:30:00Z",
                "zone_offset": "-05:00",
                "source": {"provider": "withings", "device": "BPM Connect", "device_id": "cuff_01"},
                "value": 128.0,
            },
            {
                "type": "blood_pressure_diastolic",
                "unit": "mmHg",
                "timestamp": "2026-12-01T12:30:00Z",
                "zone_offset": "-05:00",
                "source": {"provider": "withings", "device": "BPM Connect", "device_id": "cuff_01"},
                "value": 82.0,
            },
        ]
        db = MagicMock()
        db.scalar = AsyncMock(return_value="spot_row_id_1")
        with patch("spot_observations.pages", side_effect=lambda *a, **kw: _async_iter(raw_series)):
            res = await import_blood_pressure(db, MagicMock(), self.patient, self.event)
        self.assertEqual(res, {"status": "spot_observations_synced", "recorded": 1, "matched": 1})


class MonitoringPlanCoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_covering_clinician_adds_revision_preserving_primary_owner(self):
        patient = SimpleNamespace(id="pat_01_drift", clinic_id="clinic_sj_sports_med", is_active=True)
        rev1 = MonitoringPlanRevision(
            patient_id="pat_01_drift",
            revision=1,
            clinic_id="clinic_sj_sports_med",
            owner_id="dr_patel_01",
            owner_name="Dr. Patel",
            cadence="weekly",
            metrics=["resting_hr", "hrv"],
            effective_date=date(2026, 11, 15),
        )
        db = MagicMock()
        db.scalar = AsyncMock(side_effect=[patient, rev1])
        staff = {"clinician_id": "dr_chen_02", "clinician_name": "Dr. Chen", "clinic_id": "clinic_sj_sports_med", "role": "clinician"}
        payload = SaveMonitoringPlanPayload(
            cadence="daily",
            metrics=["resting_hr", "hrv"],
            effective_date=date(2026, 12, 1),
            expected_revision=1,
        )
        result = await save_plan_revision_with_coverage(db, "pat_01_drift", staff, payload)
        self.assertEqual(result["revision"], 2)
        self.assertEqual(result["owner_id"], "dr_patel_01")
        self.assertEqual(result["authored_by_id"], "dr_chen_02")


class CognitoSessionAndRbacTests(unittest.IsolatedAsyncioTestCase):
    def test_group_to_role_mapping(self):
        self.assertEqual(resolve_role_from_groups(["winslow-coordinators"]), "coordinator")
        self.assertEqual(resolve_role_from_groups(["winslow-clinicians"]), "clinician")
        self.assertEqual(resolve_role_from_groups(["winslow-admins"]), "admin")


if __name__ == "__main__":
    unittest.main()
