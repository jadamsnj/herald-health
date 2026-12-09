import unittest
from datetime import date
from unittest.mock import AsyncMock, Mock, patch
from types import SimpleNamespace

from daily_scoring import score_clinic_day

from fastapi import HTTPException

from bedrock_agent import _offline_format_summary, _offline_parse_nl_query
from main import CohortSearchRequest, agent_patient_record, local_agent_preview, outreach_status, search_or_export_cohort


REPORT_DATE = date(2026, 12, 1)


class BackendRegressionTests(unittest.IsolatedAsyncioTestCase):
    def test_local_parser_maps_age_and_drift_independently(self):
        spec = _offline_parse_nl_query("Flagged patients over 60 with 3+ days of drift")
        self.assertEqual(spec.min_age, 61)
        self.assertEqual(spec.min_streak_days, 3)
        self.assertIsNone(_offline_parse_nl_query("RHR over 100").min_age)
        self.assertIsNone(_offline_parse_nl_query("last 7 days").min_streak_days)

    def test_absent_checkin_differs_from_empty_checkin(self):
        patient = {"tier": "MISSING_SYNC", "checkin_received": False}
        context = {"summary_date": REPORT_DATE, "patient": patient}
        self.assertIn("No check-in recorded", _offline_format_summary(context, "soap"))
        patient["checkin_received"] = True
        self.assertIn("None reported", _offline_format_summary(context, "soap"))

    async def test_unrecognized_search_does_not_return_entire_clinic(self):
        request = CohortSearchRequest(clinic_id="demo", target_date=REPORT_DATE,
                                      natural_language_query="RHR over 100")
        with patch("main.parse_nl_cohort_query", new_callable=AsyncMock,
                   return_value=_offline_parse_nl_query(request.natural_language_query)):
            with self.assertRaises(HTTPException) as raised:
                await search_or_export_cohort(request, "json", None)
        self.assertEqual(raised.exception.status_code, 422)

    async def test_local_assistant_requires_unambiguous_patient(self):
        patients = [{"patient_id": "p1", "full_name": "Test One"},
                    {"patient_id": "p10", "full_name": "Test Ten"}]
        with patch("main.build_filtered_cohort", new_callable=AsyncMock, return_value=patients):
            with patch("main._offline_format_summary", return_value="summary") as summary:
                await local_agent_preview(None, "demo", REPORT_DATE, "Summarize p10.")
                self.assertEqual(summary.call_args.args[0]["patient"]["patient_id"], "p10")
                reply = await local_agent_preview(None, "demo", REPORT_DATE, "Compare p1 and p10")
                self.assertIn("specify one patient", reply["answer"])
                summary.assert_called_once()

    def test_outreach_filter_matches_flagged_incomplete_work(self):
        spec = _offline_parse_nl_query("Who needs outreach?")
        self.assertEqual(spec.tiers, ["ACTION_REQUIRED", "WATCH_LIST"])
        self.assertEqual(spec.call_status, "PENDING_OUTREACH")
        for tier in spec.tiers:
            for stored in ("PENDING_OUTREACH", "NONE"):
                self.assertEqual(outreach_status(tier, stored), spec.call_status)
            self.assertEqual(outreach_status(tier, "COMPLETED"), "COMPLETED")
        self.assertEqual(outreach_status("STABLE", "PENDING_OUTREACH"), "NONE")

    async def test_data_gaps_have_no_numeric_priority_in_assistant(self):
        patients = [dict(full_name=tier, patient_id=tier, tier=tier, priority_score=0)
                    for tier in ("INSUFFICIENT_DATA", "MISSING_SYNC", "UNSCORED")]
        with patch("main.build_filtered_cohort", new_callable=AsyncMock, return_value=patients):
            answer = (await local_agent_preview(None, "demo", REPORT_DATE, "patients over 60"))["answer"]
        self.assertEqual(answer.count("priority unavailable"), 3)
        self.assertNotIn("/100", answer)
        for patient in patients:
            self.assertIsNone(agent_patient_record(patient)["priority_score"])

    def test_insufficient_data_summary_uses_actual_scoring_reason(self):
        patient = {"tier": "INSUFFICIENT_DATA", "headline_summary": "No valid metrics synced"}
        summary = _offline_format_summary({"patient": patient, "summary_date": REPORT_DATE}, "soap")
        self.assertIn("No valid metrics synced", summary)
        self.assertNotIn("calibration", summary)

    async def test_rescoring_preserves_completed_call(self):
        row = SimpleNamespace(patient_id="p1", provider="demo", wear_time_hours=8,
                              baseline_days=0, prior_streak_days=0, high_exertion_prev_day=False)
        for field in ("rhr_bpm", "hrv_rmssd_ms", "resp_rate_brpm", "spo2_mean_pct",
                      "skin_temp_delta_c", "sleep_efficiency_pct", "rhr_mean", "hrv_mean",
                      "resp_mean", "temp_mean", "sleep_mean"):
            setattr(row, field, None)
        db = AsyncMock()
        db.execute.return_value = Mock(all=Mock(return_value=[row]))
        await score_clinic_day(db, "demo", REPORT_DATE)
        upsert = db.execute.call_args.args[0]
        updates = str(upsert.compile()).split("DO UPDATE SET ", 1)[1]
        self.assertIn("priority_score = excluded.priority_score", updates)
        # Rescoring may refresh call_status, but a COMPLETED call must be kept as-is.
        self.assertIn("call_status = CASE WHEN (daily_triage_scores.call_status = ", updates)
        self.assertIn("THEN daily_triage_scores.call_status ELSE excluded.call_status END", updates)
        self.assertEqual(upsert.compile().params["call_status_1"], "COMPLETED")
