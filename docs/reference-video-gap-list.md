# Gap list: Herald vs the reference demo ("Heads Up Overview + Demo")

Source: Jamil's 14 screenshots of the 5:13 demo, plus a summary of his screen recording. The video and its
audio could not be read directly, so anything said only in the narration is missing here.
Herald's design is its own; the demo was used for workflows only, not look or branding.

Status key: **Built** (this branch), **Had** (already in PR 1), **Next** (not built yet).

| Demo workflow | Herald status | Where |
|---|---|---|
| Clients table with metric columns, tags, column picker, search | **Built**: Patients roster, ranked by next step, columns follow the preventive-metrics ranking | `/patients`, `GET /doctor/patients/roster` |
| Client profile with tabs (profile, alert history, notes, journal, reports, time log) | **Built**: patient chart with Overview, Alert history, Notes, Tasks, Check-ins, Time log, Visits | `/patient?id=`, `GET /doctor/patients/{id}/chart` |
| View dashboard as client | **Built**: "View as patient" shows the patient's own first screen | `GET /doctor/patients/{id}/patient-view` |
| Client tags | **Built**: add/remove on the chart, filter the roster | `PUT /doctor/patients/{id}/tags`, `GET /doctor/tags` |
| Alerts library: threshold, baseline, streak alerts on any metric | **Built**: Signals, with a starter library; admins add rules; checked at 06:30 | `/signals`, `/admin/alert-rules`, `evaluate_rules` |
| Reminders and tasks | **Built**: care tasks with due dates, owner, done state; morning reminder; rules can open tasks | `/tasks`, `/doctor/tasks` |
| Notes and team-shared templates | **Built**: templates in the note composer, "save as team template" | `/doctor/note-templates` |
| Time log | **Built**: minutes per patient by activity, month total (no CPT billing in v1) | `/doctor/patients/{id}/time-log` |
| Reports with period comparison and trend stats | **Built** (clinician): 7/14/30/90-day view vs the prior period, change %, min/max, sparkline per metric | chart Overview |
| Patient dashboard of metric cards | **Built**: patient home card (one number, goal, next step, days done), then readings | `/portal` "This week" |
| Notifications that reach staff | **Built**: browser push for every in-app notification | Settings → Browser notifications |
| Calendar | **Built**: Google/Outlook calendar sync into the prep brief (plus EHR FHIR and CSV from PR 1) | Settings → Your calendar |
| Messaging, coaching notes, files shared with client | **Had** messaging and shared notes; **Next** file attachments | `/inbox`, portal |
| Add data sources: Apple Health, Oura, Fitbit, Garmin, Withings, Omron, Dexcom, etc. | **Had** Apple Health, Health Connect, WHOOP, Oura, Garmin, Withings, Fitbit, BLE cuffs (Omron via Apple Health); **Next** Dexcom CGM | Connections |
| Manage users: add clients, team members | **Had** clinic provisioning and invites; **Next** an admin screen to invite staff and set roles in-app (today via Cognito) | |
| Group dashboards: compliance score, in/out of range, filters | **Next**: tag filter on the roster covers part; a cohort view of adherence and % at BP goal is the natural next screen | |
| Assessments library (PROMIS, PSS, intake) assigned to clients | **Next**: needs a decision on which validated instruments (licensing) | |
| Lab results with ranges, PDF lab upload ("concierge") | **Next**: pull lab Observations from the EHR first; PDF transcription needs a human service decision | |
| Patient journal | **Had** daily check-ins (shown on the chart's Check-ins tab) | |
