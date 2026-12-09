# Preventive metrics on Herald screens

Ranking from the preventive-metrics research thread (full report: https://claude.ai/artifact/5tCKBNcBMzKcS4MVw1Asg5).
Code: `backend/preventive_metrics.py` (`preventive_summary`) and `web-v3/src/lib/preventiveMetrics.ts`.

**First screen** (Patients roster row, chart header, patient home)
1. Home BP 7-day average vs target (<130/80). Patients are coached to take 2 morning + 2 evening readings.
2. Days overdue on a clinician follow-up (owner, due date, done state).
3. 14-21 day BP trend (slope, mmHg a week) and day-to-day variability (SD of daily systolic, 14 days).

**One tap away** (roster columns, chart)
4. Reading adherence: reading days in the last 30. "No readings for N days" is its own state, never normal.
5. Resting HR vs the 21-day personal baseline (%).
6. Weight change over 30 and 90 days.
7. Steps 7-day average vs 7,000.

**Only when present**: sleep duration; device notifications (not built yet; must read "needs cuff confirmation"); VO2 max labelled as an estimate (not ingested yet).

**Background only, never drives rank**: HRV, vendor recovery/strain scores, biological age.

**Design rules applied**
- Each roster row ends in one verb: Call, Book visit, Confirm reading, Reply, Close follow-up, Remind to measure, Review; rows sort by it.
- Each flag carries a one-line why.
- Visit prep leads with the 7-day average, the change since the last visit and open follow-ups.
- Patient home: one number (this week's average), the goal, one next step, "4 of 7 days done", large type, plain words; after a very high reading it says the care team was alerted right away and when to call 911.

Not yet applied: medications in the prep brief (needs EHR MedicationStatement), "Titrate" as a verb (needs meds), and one-click close that writes who/what/when on every flag (tasks and signals do; BP alerts record who resolved).
