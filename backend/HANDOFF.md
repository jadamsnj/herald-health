# Herald Health developer handoff

## Which source to use

Continue development from **herald-health-v2.7.3-source-snapshot.zip**. The archive expands into `winslow-v2/`. That folder name, demo database names and several `WINSLOW_*` settings are legacy compatibility names. The product is Herald Health.

The Cloud preview was last confirmed on **v2.7.2**. The v2.7.3 archive is the current working source. Its spot measurement API passed the scheduled run’s backend regression suite. The Cloud release, desktop and mobile sign-off and migration against a copy of the earlier release were still pending when the build was interrupted. The v2.7.2 archive is the last published fallback.

The source snapshot includes demo seeds, schema upgrades, tests, an example environment file, the clinician and patient interfaces, the Companion app and AWS deployment templates. It excludes the runtime environment, private .env files, deployment secrets, database contents, and the separately supplied Open Wearables distribution.

## What the product does

- **Morning Rounds.** Clinicians review a date-based worklist, daily wearable values against a patient’s compatible baseline, health check-ins and outstanding outreach. Patient briefs offer trends, dated values, call logging, shift handoff and clinician-owned monitoring plans with effective dates and revision history. Cohort queries and CSV/XLSX exports support review.
- **Patient portal.** Staff issue a private invitation. The patient accepts sharing terms, submits check-ins and can choose a configured wearable provider. The portal and clinic show verified connection status, each source’s measurement date, when Herald Health received it, and when Open Wearables last synced the provider account. These timestamps describe different events.
- **Wearable intake.** Open Wearables manages provider authorization. Its signed notifications trigger authenticated reads. The backend scopes these reads to the consented patient, retains provenance by provider and device, and guards against duplicate deliveries. It reads source-specific records to avoid mixing measurements from different devices. Missing observations and unsupported device telemetry stay unknown. The scheduled pipeline and patient-requested history can pick up delayed data.
- **Spot measurements in the v2.7.3 snapshot.** The clinician view can show blood pressure and weight with source, original unit, measurement time, receipt time and quality. The authenticated intake requires both blood-pressure values in a single event. The supplied Open Wearables API exposes the two pressure values without a common event identifier, so this build imports source-specific weight from that API and accepts paired pressure through the direct intake. The sample uses synthetic observations.
- **Clinical Assistant and Companion.** Local preview mode runs without AWS. Bedrock direct-model chat, Bedrock Agents Classic and morning pipeline templates are optional. The Expo Companion implements short-lived pairing and Apple HealthKit or Android Health Connect permissions. Native build and physical-phone validation remain separate milestones.

## Find the code

| Area | Entry points |
| --- | --- |
| API, database and settings | `main.py`, `models.py`, `.env.example` |
| Rounds, scoring and care plans | `queries.py`, `triage_engine.py`, `daily_scoring.py`, `monitoring_plans.py`, `web/` |
| Consent and wearable connector | `patient_access.py`, `device_registry.py`, `wearables_bridge.py`, `wearable_observations.py`, `source_readings.py`, `wearable_history.py`, `source_monitoring.py` |
| Spot measurements | `spot_observations.py`, `web/spot-measurements.js`, `try_spot_measurements.py`, `tests/test_spot_observations.py` |
| Infrastructure and Companion | `aws/README.md`, `companion/README.md`, `workspace_auth.py`, `morning_pipeline.py` |
| Remaining product work | `monitoring-roadmap.md` and `HANDOFF.md` |

## Start in another workspace

1. Unzip the source snapshot and open the extracted `winslow-v2` folder. Read the **First-time setup** section of `README.md`. The demo uses Python 3.12, PostgreSQL 16 and Uvicorn. Docker runs PostgreSQL. The Python app runs in a virtual environment.
2. Start PostgreSQL, create a local .env from .env.example and set its database connection for that workspace. The demo can start with no AWS or vendor credentials. Follow the README’s seed instructions only for a fresh demo database. Add the extra 20 synthetic patients with `seed_sandbox_patients.py`.
3. Run `python -m uvicorn main:app --host 127.0.0.1 --port 8002`. Open `http://127.0.0.1:8002/` for Morning Rounds or `/docs` for the API. For a copy of an older database, use the README’s migration steps before starting. The source snapshot does not recreate records added to a previous running database.
4. Run `python -m unittest discover -s tests -v`. For the PostgreSQL integration cases, set `WINSLOW_INTEGRATION_TESTS=true` and point DATABASE_URL to a disposable database with `validation` in its name. Run `npm test` from `companion/` for the Companion flow tests.
5. With Docker running, use `.venv/bin/python try_spot_measurements.py` to populate the isolated sample described in the README. It serves a separate local demo on port 3091.

## Verified and pending

- **v2.7.2 released.** 32 backend tests on disposable PostgreSQL and five Companion tests passed. Chromium desktop and phone checks covered current, delayed, waiting and future-dated device readings. The release preserved the existing 28 synthetic patients and 19 database tables.
- **v2.7.3 working source.** The scheduled Astra run reported 35 passing backend tests. Synthetic cases covered paired blood pressure, kg and lb, patient and clinic scoping, consent, measured time, replay and source attribution. The run also exercised the supplied Withings normalization and Open Wearables serializer using synthetic data. Start by confirming a clean setup, validating the new spot view on desktop and phone, and checking the additive migration against a disposable copy of v2.7.2.
- **Live Garmin, WHOOP and Oura.** Each needs a configured and approved vendor application where applicable, public HTTPS callbacks, matching scopes and webhooks, and a consenting test participant. Verify authorization, first dated reading, late delivery, replay and disconnect for each provider. Garmin and WHOOP already passed these workflows with synthetic fixtures. The operator setup is in the README.
- **Mobile and hardware.** Sign and install the Companion on supported Apple and Android phones. Verify permission subsets, background sync and revocation. For a clinic-issued band, secure a specific model and SDK or BLE protocol, firmware and distribution terms, and samples. Test real device measurements before making hardware or clinical claims.
- **Deployment.** Verify the target AWS account and configured Bedrock access if that feature is needed. Validate the live Cognito configuration. Broader staff roles, EHR and FHIR integration, operational privacy and security, backup and recovery, clinical validation and continuous alarms remain open. The roadmap tracks clinic workflow pilots and hardware procurement separately.
