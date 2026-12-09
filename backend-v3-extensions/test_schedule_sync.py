import unittest
from datetime import datetime, timezone

from pydantic import ValidationError

from schedule_sync import FhirAppointmentUpsert, parse_csv_schedule_rows


class ScheduleSyncTests(unittest.TestCase):
    def test_fhir_appointment_validates_status_and_timezone(self):
        appt = FhirAppointmentUpsert(
            appointment_id="appt_001",
            clinic_id="clinic_sj_sports_med",
            patient_id="pat_01_drift",
            clinician_id="dr_patel_01",
            clinician_name="Dr. Arjun Patel",
            scheduled_start="2026-12-01T09:30:00-05:00",
            duration_minutes=30,
            visit_type="Post-5K Acute Review",
            fhir_status="checked-in",
            room_label="Exam 2",
        )
        self.assertEqual(appt.fhir_status, "checked-in")
        self.assertEqual(
            appt.scheduled_start.astimezone(timezone.utc),
            datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc),
        )

        with self.assertRaises(ValidationError):
            FhirAppointmentUpsert(
                appointment_id="appt_bad",
                clinic_id="clinic_sj_sports_med",
                patient_id="pat_01_drift",
                clinician_id="dr_patel_01",
                clinician_name="Dr. Arjun Patel",
                scheduled_start="2026-12-01T09:30:00",  # Missing timezone offset
            )

    def test_parse_csv_schedule_rows_normalizes_statuses_and_skips_blank_rows(self):
        csv_body = (
            "appointment_id,patient_id,scheduled_start,duration_minutes,visit_type,fhir_status,room_label\n"
            "appt_10,pat_06_stable,2026-12-01T09:00:00-05:00,20,Annual Preventive Follow-Up,arrived,Exam 1\n"
            ",pat_01_drift,2026-12-01T10:15:00-05:00,30,Same-Day Respiratory Check,unknown_state,Exam 3\n"
            ",,,,,,\n"
        )
        rows = parse_csv_schedule_rows(csv_body, default_clinic_id="clinic_sj_sports_med")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].appointment_id, "appt_10")
        self.assertEqual(rows[0].fhir_status, "arrived")
        self.assertEqual(rows[1].fhir_status, "booked")
        self.assertEqual(rows[1].room_label, "Exam 3")


if __name__ == "__main__":
    unittest.main()
