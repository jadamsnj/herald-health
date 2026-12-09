from sqlalchemy import Date, String, bindparam, text


CLINIC_COHORT_ROLLUP_SQL = text("""
WITH report_source AS (
    SELECT DISTINCT ON (patient_id) patient_id, provider, device_id
    FROM daily_summaries
    WHERE clinic_id = :clinic_id AND summary_date BETWEEN CAST(:target_date AS date) - 21 AND :target_date
    ORDER BY patient_id, summary_date DESC
),
baseline_21d AS (
    SELECT
        ds.patient_id,
        COUNT(*) AS baseline_days,
        AVG(ds.rhr_bpm) AS rhr_mean,
        STDDEV_SAMP(ds.rhr_bpm) AS rhr_std,
        AVG(ds.hrv_rmssd_ms) AS hrv_mean,
        STDDEV_SAMP(ds.hrv_rmssd_ms) AS hrv_std,
        AVG(ds.resp_rate_brpm) AS resp_mean,
        STDDEV_SAMP(ds.resp_rate_brpm) AS resp_std,
        AVG(ds.spo2_mean_pct) AS spo2_mean,
        STDDEV_SAMP(ds.spo2_mean_pct) AS spo2_std,
        AVG(ds.skin_temp_delta_c) AS temp_mean,
        STDDEV_SAMP(ds.skin_temp_delta_c) AS temp_std,
        AVG(ds.sleep_efficiency_pct) AS sleep_mean,
        STDDEV_SAMP(ds.sleep_efficiency_pct) AS sleep_std
    FROM daily_summaries ds
    JOIN report_source ref ON ref.patient_id = ds.patient_id AND ref.provider = ds.provider
                          AND ref.device_id IS NOT DISTINCT FROM ds.device_id
    LEFT JOIN daily_triage_scores dts
        ON dts.patient_id = ds.patient_id
       AND dts.clinic_id = ds.clinic_id
       AND dts.summary_date = ds.summary_date
    WHERE ds.clinic_id = :clinic_id
      AND ds.summary_date BETWEEN CAST(:target_date AS date) - 21 AND CAST(:target_date AS date) - 1
      AND (
          ds.wear_time_hours >= 4.0
          OR (
              ds.wear_time_hours = 0.0
              AND ds.provider IN ('ow:oura', 'ow:whoop', 'ow:garmin')
              AND COALESCE(ds.total_sleep_minutes, 0) >= 240
          )
      )
      AND COALESCE(dts.priority_score, 0) < 75
    GROUP BY ds.patient_id
),
recent_7d AS (
    SELECT
        p.id AS patient_id,
        AVG(ds.rhr_bpm) AS rhr_avg_7d,
        AVG(ds.hrv_rmssd_ms) AS hrv_avg_7d,
        AVG(ds.resp_rate_brpm) AS resp_avg_7d,
        ARRAY_AGG(ds.rhr_bpm ORDER BY days.ago DESC) AS rhr_spark_7d,
        ARRAY_AGG(ds.hrv_rmssd_ms ORDER BY days.ago DESC) AS hrv_spark_7d,
        ARRAY_AGG(ds.spo2_mean_pct ORDER BY days.ago DESC) AS spo2_spark_7d,
        ARRAY_AGG(ds.resp_rate_brpm ORDER BY days.ago DESC) AS resp_spark_7d
    FROM patients p
    LEFT JOIN report_source ref ON ref.patient_id = p.id
    CROSS JOIN generate_series(0, 6) AS days(ago)
    LEFT JOIN daily_summaries ds
      ON ds.patient_id = p.id AND ds.clinic_id = p.clinic_id
     AND ds.provider = ref.provider AND ds.device_id IS NOT DISTINCT FROM ref.device_id
     AND ds.summary_date = CAST(:target_date AS date) - days.ago
    WHERE p.clinic_id = :clinic_id AND p.is_active = TRUE
    GROUP BY p.id
),
prev_triage AS (
    SELECT score.patient_id, score.streak_days
    FROM daily_triage_scores score
    JOIN daily_summaries ds USING (patient_id, clinic_id, summary_date)
    JOIN report_source ref ON ref.patient_id = ds.patient_id AND ds.provider = ref.provider
                          AND ds.device_id IS NOT DISTINCT FROM ref.device_id
    WHERE score.clinic_id = :clinic_id AND score.summary_date = CAST(:target_date AS date) - 1
),
rpm_tx_30d AS (
    SELECT patient_id, COUNT(DISTINCT summary_date) AS transmitted_days_30d
    FROM daily_summaries
    WHERE clinic_id = :clinic_id
      AND summary_date BETWEEN CAST(:target_date AS date) - 29 AND :target_date
      AND wear_time_hours >= 4.0
    GROUP BY patient_id
),
rpm_calls_month AS (
    SELECT
        cl.patient_id,
        FLOOR(COALESCE(SUM(cl.duration_seconds), 0) / 60.0)::int AS interactive_minutes_month,
        MAX(cl.called_at_utc) AS last_contacted_utc
    FROM clinical_call_logs cl
    JOIN patients p ON p.id = cl.patient_id
    WHERE p.clinic_id = :clinic_id
      AND cl.called_at_utc >= date_trunc('month', CAST(:target_date AS timestamp)) AT TIME ZONE 'UTC'
      AND cl.called_at_utc < (CAST(:target_date AS timestamp) + INTERVAL '1 day') AT TIME ZONE 'UTC'
    GROUP BY cl.patient_id
)
SELECT
    p.id AS patient_id, p.full_name, p.age, p.phone_e164, p.assigned_clinician_id, p.tags,
    td.provider, td.fda_cleared_device, td.wear_time_hours, td.total_sleep_minutes,
    td.rhr_bpm, td.hrv_rmssd_ms, td.resp_rate_brpm, td.spo2_mean_pct,
    td.skin_temp_delta_c, td.sleep_efficiency_pct, td.high_exertion_prev_day,
    COALESCE(b.baseline_days, 0) AS baseline_days,
    b.rhr_mean, COALESCE(b.rhr_std, 0.0) AS rhr_std,
    b.hrv_mean, COALESCE(b.hrv_std, 0.0) AS hrv_std,
    b.resp_mean, COALESCE(b.resp_std, 0.0) AS resp_std,
    b.spo2_mean, COALESCE(b.spo2_std, 0.0) AS spo2_std,
    b.temp_mean, COALESCE(b.temp_std, 0.0) AS temp_std,
    b.sleep_mean, COALESCE(b.sleep_std, 0.0) AS sleep_std,
    r7.rhr_avg_7d, r7.hrv_avg_7d, r7.resp_avg_7d,
    COALESCE(r7.rhr_spark_7d, ARRAY[]::float[]) AS rhr_spark_7d,
    COALESCE(r7.hrv_spark_7d, ARRAY[]::float[]) AS hrv_spark_7d,
    COALESCE(r7.spo2_spark_7d, ARRAY[]::float[]) AS spo2_spark_7d,
    COALESCE(r7.resp_spark_7d, ARRAY[]::float[]) AS resp_spark_7d,
    COALESCE(pt.streak_days, 0) AS prior_streak_days,
    COALESCE(tx.transmitted_days_30d, 0) AS transmitted_days_30d,
    COALESCE(cm.interactive_minutes_month, 0) AS interactive_minutes_month,
    cm.last_contacted_utc, attempt.latest_attempt
FROM patients p
LEFT JOIN daily_summaries td
    ON td.patient_id = p.id AND td.clinic_id = p.clinic_id AND td.summary_date = :target_date
LEFT JOIN LATERAL (
    SELECT jsonb_build_object('outcome', a.outcome, 'next_step', a.next_step,
                              'attempted_at', a.attempted_at_utc, 'clinician_id', a.clinician_id) AS latest_attempt
    FROM outreach_attempts a
    WHERE a.patient_id = p.id AND a.summary_date = :target_date
    ORDER BY a.attempted_at_utc DESC, a.id DESC LIMIT 1
) attempt ON TRUE
LEFT JOIN baseline_21d b ON b.patient_id = p.id
LEFT JOIN recent_7d r7 ON r7.patient_id = p.id
LEFT JOIN prev_triage pt ON pt.patient_id = p.id
LEFT JOIN rpm_tx_30d tx ON tx.patient_id = p.id
LEFT JOIN rpm_calls_month cm ON cm.patient_id = p.id
WHERE p.clinic_id = :clinic_id AND p.is_active = TRUE;
""").bindparams(bindparam("clinic_id", type_=String), bindparam("target_date", type_=Date))

# Both series use the same current clinic roster, including patients with no rows.
CLINIC_ACTIVITY_SQL = text("""
WITH days AS (
    SELECT CAST(:target_date AS date) - n AS day
    FROM generate_series(0, 6) AS n
), roster AS (
    SELECT id FROM patients WHERE clinic_id = :clinic_id AND is_active
), transmissions AS (
    SELECT ds.summary_date AS day, COUNT(*) AS n
    FROM daily_summaries ds JOIN roster r ON r.id = ds.patient_id
    WHERE ds.clinic_id = :clinic_id AND ds.wear_time_hours >= 4
      AND ds.summary_date BETWEEN CAST(:target_date AS date) - 6 AND :target_date
    GROUP BY ds.summary_date
), checkins AS (
    SELECT c.log_date AS day, COUNT(*) AS n
    FROM patient_daily_checkins c JOIN roster r ON r.id = c.patient_id
    WHERE c.clinic_id = :clinic_id
      AND c.log_date BETWEEN CAST(:target_date AS date) - 6 AND :target_date
    GROUP BY c.log_date
)
SELECT d.day, COALESCE(t.n, 0) AS transmissions, COALESCE(c.n, 0) AS checkins
FROM days d LEFT JOIN transmissions t USING (day) LEFT JOIN checkins c USING (day)
ORDER BY d.day
""").bindparams(bindparam("clinic_id", type_=String), bindparam("target_date", type_=Date))
