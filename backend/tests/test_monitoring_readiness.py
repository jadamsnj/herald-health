import unittest
from datetime import date, timedelta

from monitoring_readiness import readiness_status


class MonitoringReadinessTests(unittest.TestCase):
    def test_onboarding_and_stopped_sharing_are_distinct(self):
        today = date(2026, 12, 1)
        self.assertEqual(readiness_status(False, False, False, [], None, today), "invite_needed")
        self.assertEqual(readiness_status(False, False, True, [], None, today), "awaiting_consent")
        self.assertEqual(readiness_status(False, True, False, [], None, today), "choose_device")
        self.assertEqual(readiness_status(True, True, False, [], today, today), "sharing_stopped")

    def test_detects_current_active_provider_with_an_expired_secondary(self):
        today = date(2026, 12, 1)
        active = {"can_import": True, "status": "Readings received", "latest_day": today - timedelta(days=1)}
        expired = {"can_import": False, "status": "Reconnect required", "latest_day": today}
        self.assertEqual(readiness_status(False, True, False, [expired, active], today, today), "readings_current")
        self.assertEqual(readiness_status(False, True, False, [expired], today, today), "reconnect")

    def test_old_and_missing_provider_data_are_distinct_from_chart_freshness(self):
        today = date(2026, 12, 1)
        device = {"can_import": True, "status": "Linked", "latest_day": None}
        self.assertEqual(readiness_status(False, True, False, [device], today, today), "awaiting_reading")
        device["latest_day"] = today - timedelta(days=2)
        self.assertEqual(readiness_status(False, True, False, [device], today, today), "reading_delayed")
        self.assertEqual(readiness_status(False, False, False, [], today, today), "readings_current")
