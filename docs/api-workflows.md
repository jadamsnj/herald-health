# Herald Health API workflows

Status as of 2026-12-09 (workflows 14-18 added on branch claude/project-thread-8izta3). Everything below runs end to end through HTTP in the test suite
(`backend/tests/test_e2e_*.py`) against a disposable PostgreSQL 16 database, on synthetic data only.

## Workflows

| # | Workflow | Main endpoints | Proven by |
| --- | --- | --- | --- |
| 1 | Invite and consent | `POST /api/v1/onboarding/invite`, `/onboarding/exchange`, `/patient/consent`, `/patient/revoke` | `test_bridges`, `test_e2e_definition_of_done` |
| 2 | Lane A cloud wearables (WHOOP, Oura, Garmin, Withings, Fitbit) | `/patient/providers`, `/patient/device-link`, `POST /webhooks/open-wearables`, `/patient/import-history` | `test_connection_events`, `test_e2e_definition_of_done` |
| 3 | Lane B phone health hubs (Apple Health, Health Connect) | `/patient/mobile-pairing`, `/mobile/exchange`, Open Wearables webhook | `test_mobile_pairing`, `test_e2e_lane_c` |
| 4 | Lane C Bluetooth cuff and Winslow Band | `/mobile/spot-observations`, `/mobile/band/daily-summary` (Companion bearer token) | `test_e2e_lane_c` |
| 5 | 21-day baseline and scoring | `score_clinic_day` via pipeline and every intake path | `test_e2e_definition_of_done` (stable and drifting patient) |
| 6 | 7 AM worklist and delivery | `POST /api/v1/jobs/run-daily-pipeline` (prepare 6:30, digest 7:00, catchup 8:30), `/doctor/morning-digest`, `/doctor/me/digest-settings`, `/doctor/me/notifications` | `test_e2e_worklist` |
| 7 | BP alerts | automatic on each reading; `/doctor/alerts`, `/doctor/alerts/{id}/resolve` | `test_e2e_bp_alerts` |
| 8 | EHR schedule and visit prep brief | `/doctor/schedule/fhir`, `/doctor/schedule/import-csv`, `POST /api/v1/jobs/sync-schedule`, `/doctor/schedule/day`, `/doctor/patients/{id}/external-ids` | `test_e2e_visit_prep` |
| 9 | Patient portal | `/patient/my-data`, `/patient/notes`, `/patient/messages`, `/patient/assistant`, `/portal/sign-in-link`; staff `/doctor/inbox`, `/doctor/patients/{id}/messages`, `/messages/draft`, `/notes` | `test_e2e_patient_portal` |
| 10 | Webhook reliability | durable retry windows for aggregate-only and half-cuff deliveries | `test_retry_windows` |
| 11 | Apple Watch | Companion pairing, Open Wearables backfill of watch RHR, HRV and sleep, Apple Health BP pairing, alerts, worklist, prep, portal | `test_e2e_apple_watch` |
| 12 | Clinic network setup | `provision_clinic.py`, `/clinic/branding`, `/admin/clinic` (branding, devices offered, BP thresholds) | `test_clinic_admin_hipaa` |
| 13 | HIPAA safeguards | access log (`/admin/audit`), rate limits, BAA gate on Bedrock, `/admin/security-posture`, `python hipaa.py` | `test_clinic_admin_hipaa` |
| 14 | Browser push | `/doctor/me/push`, `/push/subscriptions`, `/push/unsubscribe`, `/push/test`; dispatcher runs with the outbox every 30 s | `test_e2e_push_and_calendars` |
| 15 | Google / Outlook calendars | `/doctor/me/calendar-feeds` (add, read now, remove); synced by `/jobs/sync-schedule` and the 06:30 run | `test_e2e_push_and_calendars` |
| 16 | Patient roster and chart | `/doctor/patients/roster`, `/doctor/patients/{id}/chart`, `/patient-view`, `/tags`, `/doctor/tags` | `test_e2e_care_management` |
| 17 | Care tasks, note templates, time log | `/doctor/tasks`, `/doctor/note-templates`, `/doctor/patients/{id}/time-log`; morning task reminder in the digest run | `test_e2e_care_management` |
| 18 | Signals (clinic alert rules) | `/doctor/alert-rules`, `/admin/alert-rules`, `/doctor/rule-alerts`; evaluated in the 06:30 prepare run | `test_e2e_care_management` |
| 19 | Assessments: send, answer, score, safety flags | `/doctor/patients/{id}/assessments`, `/patient/assessments`, `/doctor/assessments` (review queue). PHQ-9 item 9 or urgent symptoms page on-call and create a same-day task | `test_e2e_assessments` |
| 20 | Clinic questionnaire library | `/admin/assessments/library` (empty list = all on); clinic-made forms at `/admin/assessments/forms` | `test_e2e_assessments` |
| 21 | Past assessments filed by staff | `/doctor/patients/{id}/assessments/record` (score or answers), `/doctor/assessments/{id}/document` (scan, encrypted), `/doctor/assessments/import` (CSV by MRN or Herald id; preview first) | `test_e2e_assessments` |
| 22 | Labs | EHR pull (FHIR Observation, daily in the 06:30 run), PDF upload with drafts staff confirm (Quest and Labcorp layouts read), manual entry; `/patient/my-labs` shows confirmed results only | `test_e2e_labs` |
| 23 | Dexcom CGM | Patient connects at `/patient/dexcom/connect` (OAuth); hourly sync of EGVs into daily consensus metrics; `/doctor/patients/{id}/glucose` | `test_e2e_dexcom` |
| 24 | BP goal | Clinic default 130/80 (`goal_systolic`/`goal_diastolic` in the Admin BP settings); per-patient goal at `/doctor/patients/{id}/bp-goal`. Roster, chart, cohorts and the portal all use the patient's goal | `test_e2e_care_management` |
| 25 | Cohort dashboard | `/doctor/cohorts/dashboard?tag=&clinician=&age_min=&age_max=` | `test_e2e_cohorts` |
| 26 | Staff management | `/admin/staff` invite, role, duty role, deactivate/reactivate, resend; Cognito sync when `COGNITO_USER_POOL_ID` is set; deactivated sessions refused at once | `test_e2e_staff` |
| 28 | Clinician next-step agent | Clinic protocol: `/admin/protocols` (versioned drafts, `/activate`, PDF at `/document`), no Herald default. Per patient `/doctor/patients/{id}/agent/run`: what changed (dated), why (cited), the clinic's matching step, a draft (note, visit agenda or patient message). Thin data (< protocol's valid days, default 6 of 14) or no medication list never yields a treatment step. Queue `/doctor/agent/suggestions`; only clinic admins approve at `/admin/agent/suggestions/{id}/approve` (edits, approver and time kept); `/dismiss` with a reason. Morning 06:30 run, at most weekly per patient. Bedrock may only reword clinician-facing drafts: BAA-gated, Guardrails grounding check when `BEDROCK_GUARDRAIL_ID` is set, falls back to the rule-written draft if blocked | `test_e2e_clinician_agent` |
| 29 | Treatment record and study | `/doctor/patients/{id}/treatment-events` (medication list, start, change, stop, reason not to change). Roster flag `needs_treatment_decision`: above goal 14+ days, no change or reason in 28 days. `/doctor/study/metrics`: home SBP change days 1-7 vs 84-90, control rate, follow-ups closed in 7 days, days to treatment decision, staff minutes per patient, adherence 16 of 30, each with its n and exclusions | `test_e2e_clinician_agent` |
| 30 | Bulk import and comparison group | `/admin/import/patients` (CSV or .xlsx; preview first; MRN match only; `group` enrolled or comparison). Comparison patients: `enrollment=comparison`, `is_active=false`, so no invites, alerts, worklist rows or agent runs; chart still opens. Office BP is stored as `office_blood_pressure`, never mixed with home BP. `/doctor/study/comparison?setting=office|home&months=3|6|12` compares the groups, with the note that they weren't randomized | `test_e2e_data_import` |
| 31 | Standard formats in | Same `/admin/import/patients` endpoint detects HL7 v2 (ORU^R01 results, PID demographics; MRN from the MR-typed identifier; only final results), FHIR R4 JSON (Bundle or resource: Patient, Observation incl. BP panel components), C-CDA XML (Results and Vital Signs sections; parsed with defusedxml, so DTDs and entities are refused), CSV and .xlsx. LOINC 8480-6/8462-4 become office BP, 29463-7 weight (kg converted to lb), tracked lab LOINCs become labs, and PHQ-9/PHQ-2/GAD-7/AUDIT-C total scores (44261-6, 55758-7, 70274-6, 75626-2) are filed as imported assessments. Untracked codes are listed in `notes`. Per-patient PDF lab reports stay on the chart's Labs tab | `test_e2e_clinical_formats` |
| 32 | Direct lab feeds (Quest, Labcorp, other) | Admin `/admin/lab-feeds` (per clinic account; HTTPS token shown once, or S3 file drop for SFTP via AWS Transfer Family). Interface engine posts HL7 v2 ORU^R01 to `/lab-feeds/{id}/messages` (bearer feed token) and gets HL7 ACKs; batches accepted; resends filed once; preliminary results held; corrections replace. Matching by PID-2/3/4 against MRNs and EHR ids only; otherwise `/doctor/lab-inbox` for staff to choose the patient (optionally remembering the lab's id). S3 poll every 15 min (`LAB_FEED_BUCKET`), job `/jobs/poll-lab-feeds`. EHR lab pull skips anything a feed delivered for the same test and day | `test_e2e_lab_feeds` |
| 33 | Herald Commons (cross-clinic forum) | Staff use `/forum/posts` (list with community, sort hot/new/top, search; create; get), `/forum/posts/{id}/comments` (threaded), `/forum/items/{id}/vote|report|remove`. Clinics run in separate networks, so posts go to one Herald-run hub (`FORUM_HUB_URL`, clinic key `FORUM_CLINIC_KEY`; the hub sets `FORUM_ROLE=hub` and `FORUM_HUB_CLINIC_KEYS` = JSON of clinic id to sha256 of its key). Without a hub URL it runs locally. Text is screened for identifiers in the clinic before it leaves, the author confirms no patient details, a shared protocol carries rules only, and a shared study has any number built on fewer than 11 patients suppressed. Three reports hold a post for Herald review | `test_e2e_forum` |
| 34 | Real-device test | `/doctor/patients/{id}/device-check?sources=apple,whoop,cuff` (each step passes only on server-side proof: invitation used, consent, Companion token, daily summaries by provider, cuff readings from the Companion, scoring, roster), `/device-check/score` (score now), `/mobile/status` for the Companion's "Check what my clinic received". Page `/device-test`; script in `docs/real-device-test.md`; EAS profile `testflight` | `test_e2e_apple_watch`, `test_e2e_definition_of_done`, Companion `deviceCheck.test.mjs` |
| 27 | Spanish | `Patient.preferred_language`; `/patient/language`, `/doctor/patients/{id}/language`. Portal, texts, questionnaires, lab names, assistant and Companion app follow it | `test_e2e_assessments`, Companion `strings.test.mjs` |

## Web app (web-v3)

| Page | Path | What it does |
|---|---|---|
| BP alerts | `/alerts` | Urgent readings and 14-day patterns, with chart and resolve |
| Schedule & prep | `/schedule` | Day's visits from the EHR or CSV import, expandable prep brief |
| Inbox | `/inbox` | Patient threads, assistant draft (staff always sends), care team notes |
| Settings | `/settings` | Role (clinician, care coordinator, on call) and channels (app, email, text) |
| Admin | `/admin` | Clinic branding, devices offered, BP thresholds, access log, security readiness |
| Bell | every page | Notifications, polled each minute, links to alerts or inbox |
| Patient portal | `/portal` | "This week" home (one number, goal, next step, days done), readings, BP chart, messages, notes, data assistant, SMS sign-in |
| Patients | `/patients` | Roster ranked by next step; 7-day BP vs goal, trend, follow-ups, adherence, RHR vs baseline, weight, steps; tags; column picker |
| Patient chart | `/patient?id=` | Ranked-metric header, period comparison, alert history, notes with templates, tasks, check-ins, time log, visits, view as patient |
| Signals | `/signals` | Open rule alerts and the clinic's rules, with a starter library |
| Tasks | `/tasks` | Mine or whole team, open or done, overdue flags |
| Assessments | `/assessments` | Review queue (safety answers first) and CSV import of past results |
| Cohorts | `/cohort` | Panel dashboard: share under BP goal, BP categories, 8-week trend, adherence, follow-ups, wearables, labs, PHQ-9, CGM; filters by tag, clinician, age |
| Help | `/help`, `/portal/help` | Staff FAQ; patient FAQ in English and Spanish |
| Chart tabs | `/patient?id=&tab=` | Assessments, Labs, Glucose; BP goal and patient language above the tabs |
| Admin | `/admin` | Adds Staff, Assessments (library) and Protocol tabs |
| Next steps | `/next-steps`, chart tab `next` | Agent suggestions to decide; chart tab also records medicines and decisions |
| Lab inbox | `/lab-inbox` | Lab feed results waiting for a patient; Admin, Lab feeds tab sets feeds up |
| Commons | `/commons` | Reddit-style forum: communities, votes, threaded comments, share protocol or study numbers |
| Navigation | top bar | Daily pages up front; Signals, Assessments, Lab inbox, Cohorts, Study, Commons, Connections, Settings, Admin and Help under More |
| Study | `/study` | Study endpoints with counts and exclusions |

The clinic name and colour come from the clinic's profile (`/api/v1/clinic/branding`); `NEXT_PUBLIC_CLINIC_NAME` is only a build-time fallback. For a local demo: run `python migrate.py`, then `python seed_v1_demo.py` against a demo database, start the API on 8002 with `WINSLOW_AUTH_MODE=demo`, and run `npm run build && npm start` in web-v3.

## Rules built in

- **BP alerts.** A reading at or above 180/120 opens an urgent alert. On-call staff get an in-app alert and a text page that carries no patient details. Each morning, the 14-day home pattern is checked: an average at or above 130/80, or a rising systolic slope (0.5 mmHg a day or more, with week 2 at least 5 mmHg above week 1). A match sends care coordinators a soft in-app ping, then one reminder a day. The alert closes when the pattern clears. Thresholds follow American Heart Association categories and can be changed per clinic with `WINSLOW_BP_ALERT_CONFIG`.
- **Who is notified.** Each staff member has a role (`clinician`, `care_coordinator`, `on_call`) and channels (`web`, `email`, `sms`) at `/doctor/me/digest-settings`. Patient messages go to on-call staff first, then to coordinators, plus the assigned clinician.
- **AI.** The portal assistant explains the patient's own numbers and drafts replies for staff. It never sends a reply by itself. Prompts carry readings only, with no names or contact details. Without Bedrock settings it falls back to a fixed, rule-based explanation.
- **Missing data.** The prep brief shows no score as `triage: null`, with talking points such as "No home blood pressure readings in the last 14 days". It never shows missing data as stable.
- **Matching.** EHR patients and practitioners are matched only through explicit links (`/external-ids`), never by name.

## New settings

| Variable | Purpose |
| --- | --- |
| `WINSLOW_BP_ALERT_CONFIG` | JSON overrides, e.g. `{"urgent_systolic":180,"elevated_mean_systolic":135}`. A clinic's saved thresholds (Admin page) win over this. |
| `WINSLOW_ENV` | `production` makes the API refuse to start until every required readiness check passes |
| `WINSLOW_AUDIT_LOG` | Access log on or off. On by default outside demo mode. |
| `WINSLOW_AWS_BAA_SIGNED` | `true` only after the AWS BAA is accepted. Until then Bedrock is not sent patient data outside demo mode. |
| `WINSLOW_DB_TLS`, `WINSLOW_DB_ENCRYPTED_AT_REST`, `WINSLOW_SMS_BAA_SIGNED` | Attestations checked by `python hipaa.py` |
| `WINSLOW_ASSISTANT_DAILY_LIMIT`, `WINSLOW_DRAFT_DAILY_LIMIT`, `WINSLOW_SIGNIN_PHONE_HOURLY_LIMIT`, `WINSLOW_SIGNIN_IP_HOURLY_LIMIT` | Rate limits (defaults 30, 300, 5, 20) |
| `WINSLOW_ONCALL_PHONE` | Extra number paged for urgent BP |
| `BEDROCK_PORTAL_MODEL_ID` | Bedrock model for the portal assistant and reply drafts |
| `WINSLOW_VAPID_PUBLIC_KEY`, `WINSLOW_VAPID_PRIVATE_KEY`, `WINSLOW_VAPID_SUBJECT` | Browser push. Generate with `python web_push.py --generate-keys`, once per clinic network |
| `WINSLOW_PUSH_HOSTS` | Extra push-service hosts to allow (the major browsers' are built in) |
| `WINSLOW_CALENDAR_KEY` | Fernet key that encrypts calendar addresses (falls back to `WINSLOW_DELIVERY_KEY`) |
| `WINSLOW_CALENDAR_HOSTS`, `WINSLOW_CALENDAR_MRN_PATTERN` | Extra ICS hosts to allow; the regex that finds an MRN in an event |
| `WINSLOW_DOCUMENT_KEY` | Fernet key for uploaded lab reports and scanned forms (falls back to `WINSLOW_DELIVERY_KEY`) |
| `WINSLOW_TOKEN_KEY` | Fernet key for Dexcom tokens (falls back to `WINSLOW_DELIVERY_KEY`) |
| `DEXCOM_CLIENT_ID`, `DEXCOM_CLIENT_SECRET`, `DEXCOM_REDIRECT_URI`, `DEXCOM_ENV` | Dexcom API v3 app (`sandbox` or `production`); redirect is `https://<clinic>/api/v1/dexcom/callback` |
| `COGNITO_USER_POOL_ID`, `AWS_REGION` | In-app staff management writes to this pool; the task role needs `cognito-idp:AdminCreateUser`, `AdminAddUserToGroup`, `AdminRemoveUserFromGroup`, `AdminDisableUser`, `AdminEnableUser`, `AdminUserGlobalSignOut` on it |
| `BEDROCK_AGENT_MODEL_ID`, `BEDROCK_GUARDRAIL_ID`, `BEDROCK_GUARDRAIL_VERSION` | Optional rewording of clinician agent drafts (after the BAA). Create the guardrail with a contextual grounding check at 0.7 and denied topics for new diagnoses, doses and urgent-symptom advice |
| `LAB_FEED_BUCKET` | S3 bucket for lab file drops (`<clinic>/<feed>/incoming/`, moved to `processed/` or `failed/`); task role needs s3:ListBucket, GetObject, PutObject, DeleteObject on it |
| `NEXT_PUBLIC_HERALD_SUPPORT_CONTACT` | Herald support phone or email shown on the help pages |
| `FHIR_BASE_URL`, `FHIR_TOKEN_URL`, `FHIR_CLIENT_ID`, `FHIR_PRIVATE_KEY_PATH`, `FHIR_KEY_ID`, `FHIR_SCOPE`, `FHIR_SCHEDULE_FILTER` | SMART Backend Services pull of the EHR schedule |

Run `python migrate.py` (Alembic) before each release. It's safe to re-run; a database made by the old `upgrade_v274.py` is adopted on its first run. New schema changes: edit `models.py`, then `alembic revision --autogenerate -m "..."` from `backend/`, review the file, and commit it. `tests/test_migrations.py` fails if the migrations and models differ.

Infrastructure for each clinic network is Terraform in `deploy/terraform/` (see its README).

## Open items

### Needs Jamil (Mac, phone or accounts)
1. **Svix to Herald webhook on the Mac.** Retry with `SVIX_WHITELIST_SUBNETS='["<mac tailscale ip>/32"]'`, then send a test delivery.
2. **iPhone Companion build.** Run `npm install`, `npx expo prebuild`, `npx expo run:ios --device`. Grant Health permissions, which now include blood pressure and weight. Confirm one dated reading appears in Connections.
3. **WHOOP developer app.** Create it and add its client id and secret to Open Wearables. The live sign-in has only been exercised with fixtures.
4. **EHR access.** Each EHR needs its own registration: an Epic backend app, an athenahealth or eCW developer account. Each one supplies a client id, and Herald needs a key pair whose public JWK is registered with the EHR.
5. **AWS BAA.** Accept it in AWS Artifact before any real patient data or Bedrock prompts.
6. **Paging thresholds.** Defaults are AHA (180/120 urgent, 130/80 trend). Confirm or change them; each clinic can also adjust them on the Admin page.
7. **AWS account and first clinic.** Pick the AWS account and domain, then follow [deploy-runbook.md](deploy-runbook.md) for the first clinic network (Cognito pool, RDS, ECS, Open Wearables tenant).
8. **Consent text.** Have the authorization document reviewed (legal) before the first real patient.
9. **Texting BAA.** Ask Telnyx for a BAA, or choose a texting vendor that signs one.
10. **Rotate exposed credentials.** START-HERE says some local passwords were shared in chat; rotate them.
11. **Browser push keys.** Run `python web_push.py --generate-keys` per clinic network and store the three values as secrets.
12. **Calendar key.** Set `WINSLOW_CALENDAR_KEY` (a Fernet key) per clinic network before clinicians connect calendars.
13. **Dexcom developer app.** Register at developer.dexcom.com, set the redirect to `https://<clinic>/api/v1/dexcom/callback`, test in sandbox, then apply for production access.
14. **Cognito permissions.** Give the app's task role the Cognito admin actions listed under New settings so admins can manage staff in the app.
15. **Spanish review.** Have a native speaker (ideally clinical) read the patient Spanish, and check the PHQ-9/GAD-7 Spanish wording against the official files at phqscreeners.com before clinical use.
16. **Quest and Labcorp direct feeds.** Each needs an agreement per clinic account (results delivered as HL7 v2 ORU). Until then results come from the EHR or PDF upload.

### Known gaps (code)
- **Worklist and Cohort pages** are still the v3.1 originals. The new Patients page covers the roster and tag filters; Cohort is off the main menu.
- **Device notifications** (irregular rhythm, sleep apnea, hypertension) and **VO2 max** aren't ingested yet; the research says to show them as "needs cuff confirmation" and "estimate".
- **Medications** come from staff entries or the intake form, not yet from EHR MedicationStatement. The guideline library entries in `clinician_agent.GUIDELINES` are Herald summaries that need a clinician's check against the source before launch.
- **Companion Bluetooth sync** is wired into `App.js` (Sync blood pressure cuff) for standard GATT 0x1810 cuffs; it needs the native TestFlight build to run. The Winslow Band screen isn't wired yet.
- **iPhone push** works only after the clinician adds Herald to the Home Screen (Apple's rule for web push).
- **Microsoft Graph / Google API calendar sync** isn't built; the private iCal address covers both without OAuth, read-only.
