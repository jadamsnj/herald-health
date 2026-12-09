# Herald Health API workflows

Status as of 2026-12-09. Everything below runs end to end through HTTP in the test suite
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

## Web app (web-v3)

| Page | Path | What it does |
|---|---|---|
| BP alerts | `/alerts` | Urgent readings and 14-day patterns, with chart and resolve |
| Schedule & prep | `/schedule` | Day's visits from the EHR or CSV import, expandable prep brief |
| Inbox | `/inbox` | Patient threads, assistant draft (staff always sends), care team notes |
| Settings | `/settings` | Role (clinician, care coordinator, on call) and channels (app, email, text) |
| Bell | every page | Notifications, polled each minute, links to alerts or inbox |
| Patient portal | `/portal` | Readings, BP chart, messages, notes shared by the clinic, data assistant, SMS sign-in |

`NEXT_PUBLIC_CLINIC_NAME` sets the clinic name in the header and must be set when running `next build`. For a local demo: run `python upgrade_v274.py`, then `python seed_v1_demo.py` against a demo database, start the API on 8002 with `WINSLOW_AUTH_MODE=demo`, and run `npm run build && npm start` in web-v3.

## Rules built in

- **BP alerts.** A reading at or above 180/120 opens an urgent alert. On-call staff get an in-app alert and a text page that carries no patient details. Each morning, the 14-day home pattern is checked: an average at or above 130/80, or a rising systolic slope (0.5 mmHg a day or more, with week 2 at least 5 mmHg above week 1). A match sends care coordinators a soft in-app ping, then one reminder a day. The alert closes when the pattern clears. Thresholds follow American Heart Association categories and can be changed per clinic with `WINSLOW_BP_ALERT_CONFIG`.
- **Who is notified.** Each staff member has a role (`clinician`, `care_coordinator`, `on_call`) and channels (`web`, `email`, `sms`) at `/doctor/me/digest-settings`. Patient messages go to on-call staff first, then to coordinators, plus the assigned clinician.
- **AI.** The portal assistant explains the patient's own numbers and drafts replies for staff. It never sends a reply by itself. Prompts carry readings only, with no names or contact details. Without Bedrock settings it falls back to a fixed, rule-based explanation.
- **Missing data.** The prep brief shows no score as `triage: null`, with talking points such as "No home blood pressure readings in the last 14 days". It never shows missing data as stable.
- **Matching.** EHR patients and practitioners are matched only through explicit links (`/external-ids`), never by name.

## New settings

| Variable | Purpose |
| --- | --- |
| `WINSLOW_BP_ALERT_CONFIG` | JSON overrides, e.g. `{"urgent_systolic":180,"elevated_mean_systolic":135}` |
| `WINSLOW_ONCALL_PHONE` | Extra number paged for urgent BP |
| `BEDROCK_PORTAL_MODEL_ID` | Bedrock model for the portal assistant and reply drafts |
| `FHIR_BASE_URL`, `FHIR_TOKEN_URL`, `FHIR_CLIENT_ID`, `FHIR_PRIVATE_KEY_PATH`, `FHIR_KEY_ID`, `FHIR_SCOPE`, `FHIR_SCHEDULE_FILTER` | SMART Backend Services pull of the EHR schedule |

Run `python upgrade_v274.py` on existing databases. It's safe to re-run, and it adds the new tables and the `digest_subscriptions.role` column.

## Open items

### Needs Jamil (Mac, phone or accounts)
1. **Svix to Herald webhook on the Mac.** Retry with `SVIX_WHITELIST_SUBNETS='["<mac tailscale ip>/32"]'`, then send a test delivery.
2. **iPhone Companion build.** Run `npm install`, `npx expo prebuild`, `npx expo run:ios --device`. Grant Health permissions, which now include blood pressure and weight. Confirm one dated reading appears in Connections.
3. **WHOOP developer app.** Create it and add its client id and secret to Open Wearables. The live sign-in has only been exercised with fixtures.
4. **EHR access.** Each EHR needs its own registration: an Epic backend app, an athenahealth or eCW developer account. Each one supplies a client id, and Herald needs a key pair whose public JWK is registered with the EHR.
5. **AWS BAA.** Accept it in AWS Artifact before any real patient data or Bedrock prompts.
6. **Paging thresholds.** Defaults are AHA (180/120 urgent, 130/80 trend). Confirm or change them.

### Known gaps (code)
- **Web UI follow-ups.** No browser push yet (the bell polls every 60 s). The Worklist and Cohort pages are the v3.1 originals and don't yet link to alerts or messages.
- **Companion keychain.** `pairPhone` can store the Bluetooth token, but `App.js` still needs a keychain-backed store (`expo-secure-store`) and a native rebuild.
- **Rate limits.** The patient assistant and `/portal/sign-in-link` have no per-IP or per-patient limits yet.
- **Web push.** "Web notifications" are an in-app feed today. Browser push (Web Push/VAPID) is not built.
- **Calendar sources.** Calendars without patient ids (Google, Outlook) are supported only through CSV with MRNs. ICS and Graph sync aren't built.
- **Migrations.** These are still idempotent `upgrade_*.py` scripts. Alembic before live PHI.
- **Multi-clinic.** Still one clinic per deployment (`WINSLOW_CLINIC_ID`). The plan for each clinic's own network is a separate deployment per clinic.
