# Herald Health v2.7.3

Herald Health is a remote patient monitoring workspace built with FastAPI, PostgreSQL and a browser interface. The starter dataset contains eight synthetic patients. The sandbox expansion adds twenty more. The default synthetic demo has no clinician authentication; v2.3 adds an optional Cognito login and scoped patient access. The triage model has not been clinically validated. Use the included synthetic records to explore it.

## Upgrade the running Mac demo from v2.4 through v2.7.2

1. Save the v2.7.3 source ZIP in your Downloads folder. In your server Terminal tab press Control+C.
2. In Terminal paste the following block. It uses the project directory and Python environment from the existing Mac demo. The ZIP includes the application, tests and example settings. Your private settings are in the separate local `.env` file.

```sh
cd ~/Documents/Code &&
unzip -o ~/Downloads/herald-health-v2.7.3-source.zip &&
cd winslow-v2 &&
.venv/bin/python upgrade_wearables.py &&
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

3. Open http://127.0.0.1:8002/operations in Chrome. The upgrade copies the source information on existing daily summaries into a new table and retains the same patient roster. You can run the migration again safely. Seeding is only needed for a fresh database.

## Connect Garmin and WHOOP

Herald Health uses the Garmin and WHOOP adapters in the supplied Open Wearables service. Its patient portal discovers enabled, credentialed providers after consent. The clinic keeps vendor credentials on its Open Wearables backend. Set its public HTTPS origin in `API_BASE_URL` and allow Herald Health's `/connect` page as the post-authorization return destination.

**Garmin.** Register a legal entity with the Garmin Connect Developer Program, obtain evaluation access to the Health API and select the approved sleep, daily and HRV data types and patient permissions in API Tools. Configure `GARMIN_CLIENT_ID` and `GARMIN_CLIENT_SECRET` in Open Wearables. Register `{API_BASE_URL}/api/v1/oauth/garmin/callback` for the adapter's PKCE flow. Run `make garmin_webhook_url` in the Open Wearables checkout and register its generated secret-path URL for permitted data types, deregistrations and permission changes. After configuring these endpoints, set `GARMIN_ACCEPT_WEBHOOKS_WITHOUT_TOKEN=false` and restart Open Wearables. Historical backfill requires the patient's separate Garmin grant. Production use requires Garmin's approval.

**WHOOP.** Create an app in the WHOOP Developer Dashboard. Register `{API_BASE_URL}/api/v1/oauth/whoop/callback` and configure `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` in Open Wearables. Configure matching app and `WHOOP_DEFAULT_SCOPE` permissions. The supplied adapter defaults to `offline read:cycles read:sleep read:recovery read:workout read:body_measurement read:profile`. Retain offline access for refresh and profile access for identity. Enable only data domains required by your enabled sync jobs. Register `{API_BASE_URL}/api/v1/providers/whoop/webhooks` for prompt updates. The adapter can also poll. Verify the app's permitted users and distribution status in the developer dashboard.

**Herald Health.** Configure the Open Wearables origin, service key and endpoint-specific Svix signing secret described below. In Open Wearables register the Herald Health HTTPS endpoint `/api/v1/webhooks/open-wearables` for connection creation/revocation and sleep or supported measurement notifications. Resting heart rate, RMSSD, SDNN, oxygen saturation and respiratory rate can use granular subscriptions. Herald Health fetches authenticated daily measurements for each source, non-nap sleep sessions and WHOOP recovery components. It retains the source name and HRV method, and leaves absent measurements unknown. Run `.venv/bin/python check_wearable_setup.py --provider garmin` and repeat with `--provider whoop` to check discovery. Complete the full invitation and vendor sign-in with a consenting test account before offering either provider to patients. Provider-shaped fixtures exercise the software flow; each vendor still needs live verification.

**When readings arrive.** Open Wearables emits series-created notifications for raw samples. It excludes calendar-period and sleep-session aggregates from those notifications, so a Garmin daily reading or WHOOP recovery can arrive without a corresponding event. With the scheduler enabled, each new clinic pipeline phase checks the report date and previous date for consenting, connected patients. The patient’s history import checks the 21 calendar days through the request date and the pipeline retries pending requests. Corrections outside these windows, days a provider has not supplied, and data outside the patient's grant can remain missing. On a same-provider replay, an attributable source record replaces a legacy combined projection even if the device key has changed. Historical records outside a replay retain their original provenance.

## Try synthetic blood pressure and weight

In Morning Rounds, select a clinic report date, open a patient and choose **Spot measurements**. The view shows measurements recorded for that clinic-local day, with the source, original unit, measured time, receipt time and reported quality. A paired cuff event contains both systolic and diastolic pressure in mmHg. Direct weight can use kg or lb. An empty day remains empty.

From the extracted source folder with Docker Desktop running and the project’s Python environment installed, run:

```sh
.venv/bin/python try_spot_measurements.py
```

Open http://127.0.0.1:3091/#patients and select **Marcus Vance → Spot measurements**. On December 1, 2026, the prototype shows **122/80 mmHg** with the cuff’s “motion flagged” quality and **159.5 lb** with unknown quality. Select November 30 to see the older **72.6 kg** reading. The example sends synthetic records through the invitation, consent and observation APIs in a temporary local clinic. Press Control+C to close it and remove its database. The command requires port 3091 to be free. Your existing demo can keep running.

## Review a patient’s monitoring plan

In Morning Rounds, open a patient and choose **Monitoring plan**. Select the metrics to review, the review cadence and the effective date, then save the revision. The signed-in clinician becomes the plan owner. The owner can add revisions. Reopen the plan to review the version effective on the selected date and the full revision history. If another window saved a change, reopen the plan before editing again.

## Review monitoring readiness

Open **Connections** and use **Monitoring readiness** to find patients waiting on an invitation, consent, a provider connection, or a first reading. Readings dated yesterday or today count as recent. In demo mode the workspace uses its configured report date for freshness. An outstanding invitation uses its real expiration time. Select a patient in the list to prepare a private invitation. In **All patients**, stopped sharing remains visible alongside the last dated clinical record.

The readiness list covers data collection and onboarding. Use Morning Rounds for clinical review. See the [monitoring roadmap](monitoring-roadmap.md) for the next capabilities and pilot measures.

## Check device source status

Open **Connections → Device source status** and choose a patient. Expand a source to see its most recent measurement day, when Herald Health received a source-attributed reading, when the provider last reported syncing the connection, and when Herald Health last checked access. The patient can inspect their own sources after consent. A fresh access check or provider sync can coexist with delayed measurements. Garmin and WHOOP can update the provider sync time during webhook processing. Historical imports can leave it unchanged. Times are displayed in UTC.

Freshness uses the current calendar date in the clinic’s time zone. A measurement dated today or yesterday is current. Older dates indicate a delay. Future-dated records are flagged separately. Battery and hardware availability remain unknown when the source supplies no verified telemetry. Wear time is available for direct records that explicitly supply it. Open Wearables summaries cannot establish how long the patient wore the device.

## Connect a wearable and verify its first reading

1. In your own Open Wearables deployment enable the provider, configure its approved OAuth credentials and allow the Herald Health HTTPS return URL ending in `/connect`. Configure Herald Health’s Open Wearables API origin, API key and endpoint-specific Svix signing secret. A legacy private enrollment mapping also requires matching consent recorded in Herald Health. Register the HTTPS webhook ending in `/api/v1/webhooks/open-wearables`. The live provider needs to reach Open Wearables' OAuth callback. Its webhook delivery service needs to reach Herald Health. A Mac loopback address is suitable for the local demo.
2. From the project folder, run `.venv/bin/python check_wearable_setup.py --provider oura`. It checks provider discovery and reports missing settings by name. It reads no patient records.
3. In **Connections**, select a test patient and create their private invitation. The patient opens it, accepts the clinic authorization, chooses an enabled provider and signs in with that provider. After return, Herald Health checks the connection using the upstream API and the patient’s enrolled identity. **Sign-in started** means a sign-in URL was issued. **Linked · waiting for first reading** means the provider confirms access.
4. Enable both `connection.created` and `connection.revoked` on the existing Svix endpoint. When either arrives, Herald Health checks the current connection with Open Wearables. At the next page load, the patient and clinic can see a provider disconnect or an expired grant even if the device sends no more readings.
5. **Check connection status** refreshes verified access. **Share the last 21 days** imports available daily summaries through today. A temporary upstream failure leaves a durable request. The patient can retry it, or the next morning pipeline can process it. A completed request for the same patient and end date returns its recorded count. Regular signed events and the clinic pipeline keep processing new readings. An empty day or missing wearable service still allows a patient check-in.
6. Open **Connections → Patient device connections** to see the latest measurement day and access-check time. Readings older than yesterday in the clinic timezone display **Reading delayed**. Expired and revoked provider access have distinct statuses. Stopping sharing in Herald Health blocks imports and removes pending history requests. Patients can separately remove the grant at their provider.
7. When two verified devices are available for the same patient, staff can choose a preferred provider starting with tomorrow’s dated readings. **Daily ledger → Device sources** shows the selected source and extra observations. With no explicit preference the established daily source stays selected. This is a continuity rule, not a validation of any brand’s accuracy.

The archive stores each source delivered by Open Wearables, including the writer/device when supplied. Daily measurements use provider-filtered, source-specific period records. Imported history from older versions may carry only the winning source of a previously combined upstream summary. RMSSD and SDNN have separate fields. Unknown wear time appears as a dash in the source detail and contributes zero qualifying days. The legacy daily projection retains its zero sentinel for compatibility. No device receives clearance based on brand name. Herald Health Companion supplies an opt-in mobile pairing flow for Apple Health and Health Connect. See [the Companion pilot guide](companion/README.md) for build, permissions, disconnect and device verification. The direct Bluetooth band still requires its device protocol or SDK. This build exercises the cloud provider contract with synthetic data. A live pilot requires a configured Open Wearables deployment and a consenting test participant.

## Connect Clinical Assistant with Amazon Bedrock

If your Mac demo already runs and your AWS CLI test succeeded, use the same profile and model in the project’s `.env`. Add the third line to enable the chat tab.

```dotenv
AWS_PROFILE=Winslow
AWS_REGION=us-east-2
BEDROCK_ASSISTANT_MODEL_ID=amazon.nova-lite-v1:0
```

Restart Uvicorn, open **Clinical assistant**, and ask “Review Hannah Kim’s last seven days.” **Amazon Bedrock · Direct model** means the chat is configured for Converse. **Amazon Bedrock response** means the chat request completed with that integration. The assistant can query a cohort, fetch an individual record and review dated history. Herald Health runs the database lookups within the selected clinic and report date. Error messages appear in the chat when AWS access or the model call fails.

The chat setting is independent of the filter and summary settings. An installation already using a configured Bedrock Agents Classic alias continues to use it. Direct Bedrock calls require a supported tool-calling model and `bedrock:InvokeModel` access. Try the integration with synthetic records.

## Add 20 synthetic patients

For an existing seeded demo database, run this from the project folder:

```sh
.venv/bin/python seed_sandbox_patients.py
```

This adds 20 fictional patients to the original eight. Their lookback data includes 8 stable, 5 watch-list, 3 action-required, 2 missing-sync and 2 short-baseline examples for the configured report date. The script uses fixed test IDs and adds only missing patients. It preserves existing patients, check-ins, call logs and chart changes. It requires demo mode and writes to the database selected in your existing settings. Open Morning Rounds on the report date printed by the script.

For a fresh installation, first use the first-time setup below to create and seed the original eight patients.

## Try a morning review

1. Open **Morning rounds**. The clinic worklist opens in priority order. Select **My patients** to focus on records assigned to the configured clinician. **Pending outreach** shows flagged records with an open outreach task. **Data gaps** shows missing syncs, insufficient data and unscored records.
2. Select a name and check the patient ID, clinician and reason for review. The brief opens the signal named in an HRV or SpO₂ flag. Use **RHR**, **HRV**, or **SpO₂** to switch the chart. The dashed line marks the baseline mean. Gaps represent missing readings. **Daily values** gives the same observations as a dated table.
3. Read the patient’s check-in alongside the wearable measurements. In **Log call**, choose **Reached patient** and enter the actual conversation duration to close the selected day's outreach task. Choose **No answer** or **Left voicemail** and write the next step to keep the task open. The attempt adds zero interactive minutes. The brief records the attempt time in UTC, who made it, and the follow-up instruction. Pending patients carry that instruction into the copied or printed handoff for the selected report date. **Next pending** opens another flagged patient. RPM minutes accrue on the actual call date.
4. Select **Shift handoff** to review outstanding outreach, completed flagged outreach and data gaps across the clinic. Copy or print the list with the report date, patient IDs, owners and reasons for review. On a phone, expand **Patient worklist** to choose a record and use **Back to queue** to return.
5. In **Practice impact**, the seven-day counts use the current active clinic roster. A wearable patient-day requires at least four hours of wear. The check-in chart counts submitted daily records. Outreach completion uses the selected report day. These totals describe activity.
6. Use **Staff capacity model** to explore a purchasing decision. Enter your own hourly staff cost, expected weekly hours freed, working weeks and annual license cost. The $10,000 starting assumption is editable. Net annual capacity value equals hours × weeks × hourly cost, less license cost. Estimate time savings with a timed practice pilot. This model excludes implementation costs and reimbursement.

The unsuccessful-call workflow uses the action-list element of the I-PASS handoff described by AHRQ. The receiving clinician can see what was tried, who tried it and what action remains. Status labels, visible keyboard focus and dated chart tables support accessible review. The demo has undergone functional browser checks. Clinical validation, accessibility certification and production privacy controls require separate evaluation.

- AHRQ PSNet, Handoffs — https://psnet.ahrq.gov/primer/handoffs
- W3C, Web Content Accessibility Guidelines 2.2 — https://www.w3.org/TR/WCAG22/

## Upgrading an existing v2, v2.1 or v2.2 database

With the new source, your existing database configuration and the virtual environment active, run `python upgrade_outreach.py` and `python upgrade_wearables.py` once before restarting Herald Health. This adds the outreach-attempt table and index while retaining existing calls and records. Fresh demo installs create the table during seeding. The handoff instruction is attached to the selected report date. It does not send a reminder.

## First-time setup on a Mac

Install Docker Desktop for Mac from https://www.docker.com/products/docker-desktop/ and Python 3.12 from https://www.python.org/downloads/macos/. Open Docker Desktop and wait for its engine to start.

Download the v2.7.3 source ZIP and double-click it in Finder to extract it. Open Terminal using Spotlight (Command + Space), type `cd ` including the space, drag the extracted folder containing this README into Terminal, and press Return. Run each block below from that folder.

### 1. Start the demo database

This creates a separate v2 demo database on port 5433.

```sh
docker run --name winslow-v2-pg -d \
  -e POSTGRES_USER=winslow_app \
  -e POSTGRES_PASSWORD=StrongPassword \
  -e POSTGRES_DB=winslow_v2_demo \
  -p 127.0.0.1:5433:5432 postgres:16
docker exec winslow-v2-pg pg_isready -U winslow_app
```

The first download can take a few minutes. If the last line says “no response”, run the pg_isready command again until it says “accepting connections”.

### 2. Install Herald Health

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

### 3. Load the synthetic records and start the app

Run the seed command once. Running it again replaces the demo clinic's patient records and calls in the configured database.

```sh
python seed_winslow_data.py
python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

Leave Terminal open and visit http://127.0.0.1:8002/ in your browser. The demo opens on December 1, 2026. The API documentation is at http://127.0.0.1:8002/docs.

### Next time

Press Control + C in Terminal to stop the app. To start it again, open Docker Desktop, return to the extracted folder in Terminal and run these commands.

```sh
docker start winslow-v2-pg
source .venv/bin/activate
python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

## AWS and local mode

The demo works without AWS. In that configuration, **Clinical assistant** labels its answers as **Local preview**. Follow the direct Bedrock steps above to enable chat using your Mac AWS profile. See `aws/README.md` for the AWS connections, including existing Bedrock Agents Classic aliases and the morning scheduler.

## Verify the backend

In the activated environment run `python -m unittest discover -s tests -v`. The regression tests use synthetic fixtures. The live demo uses PostgreSQL 16. Configuration lives in .env.example. WINSLOW_DEMO_DATE controls the opening report date.


## What v2.3 adds

Open **Connections** in the workspace navigation, or visit `/operations`.

- Create a 24-hour, single-use invitation for an existing patient or a new adult patient. Share the private link directly; optional SMS queues only when delivery is enabled and configured. Creating a new invitation invalidates older unused invitations for that patient.
- Patients review the configured authorization document, choose from the enabled and configured Open Wearables cloud providers, and complete a mobile check-in. The browser never receives the Open Wearables API key. The check-in identity and clinic come from an opaque, seven-day HttpOnly session, not submitted patient IDs. A reused/expired invite needs reissuance by the clinic.
- Signed Svix events trigger authenticated recovery/sleep summary reads. Failed deliveries roll back their receipt and can be retried. Duplicate event IDs do not ingest twice. Patient revocation blocks subsequent imports and check-ins. Remove the upstream device connection in the provider account separately.
- The morning pipeline reconciles delayed summaries, scores changed dates, optionally prepares SOAP summaries, and queues generic clinician notifications. Each clinic/date/phase has a durable deduplication record; a partial run may retry. The operations page shows pipeline and outbox state.
- Acute thresholds are evaluated before calibration/wear-time gates. An uncalibrated concerning reading stays flagged for clinical confirmation. Unknown wear time does not create a qualifying RPM day. SDNN is not relabeled as RMSSD.

The interface remains the existing lightweight FastAPI/browser application; this release does not rewrite it in Next.js. Native Apple Health/Health Connect/Bluetooth integration and EHR write-back remain separate projects. The uploaded Open Wearables source is the contract reference; provider availability, test-user limits, price claims and vendor compliance claims from the proposed architecture are not assumed.

## Try the new patient flow locally

1. Follow the Mac setup above. Use **http://127.0.0.1:8002** consistently; it must match `WINSLOW_PUBLIC_URL` in `.env` exactly.
2. Open **Connections** and select a synthetic patient. Click **Create invitation**, then **Copy private link**.
3. Open that link in another browser profile or a private window. Review the demo authorization, agree, then choose the three ratings and submit. Refresh: the page confirms today's check-in was received. The device section accurately reports that no live service is configured yet.
4. Open the clinician workspace, set its report date to today's date, and inspect that patient's check-in. The synthetic default report date remains December 1.
5. **Stop future sharing** ends patient access and future imports. Existing clinical records remain. To resume, issue a new invitation and obtain authorization again.

Do not send the owner-only Codex preview link to real patients or use it as an external webhook destination. A publicly reachable HTTPS deployment with production authentication is required for real connections.

## Connect your self-hosted Open Wearables service

Set these server-side values in `.env` (or deployment secrets), then restart Herald Health:

```dotenv
OPEN_WEARABLES_URL=https://your-open-wearables-api.example
OPEN_WEARABLES_API_KEY=your-server-api-key
OPEN_WEARABLES_WEBHOOK_SECRET=whsec_your-endpoint-signing-secret
```

The URL must be the API origin, without an `/api/v1` suffix. Configure HTTPS trust normally; do not disable certificate validation. Set `OUTGOING_WEBHOOKS_ENABLED=true` in Open Wearables and add the Herald Health endpoint `https://your-herald-health.example/api/v1/webhooks/open-wearables` in its Svix setup. Subscribe to `connection.created`, `connection.revoked`, `sleep.created`, `heart_rate.created`, `heart_rate_variability.created`, `spo2.created`, and `respiratory_rate.created`. Configure the endpoint's signing secret above. For narrower subscriptions, choose the supported granular measurement types listed above. The webhook receipt records replays of the same signed message.

Configure each provider's OAuth application in Open Wearables, enable its provider, and add `https://your-herald-health.example/connect` to `OAUTH_REDIRECT_ALLOWLIST`. The device picker is populated by the service's configured cloud providers. Herald Health stores the actual Open Wearables UUID returned by user creation. Provider passwords and refresh tokens stay with Open Wearables. The `external_user_id` field is used only to recover a create-user request after a network interruption; summary calls always use the UUID.

For pre-existing users with documented consent, an optional private `OPEN_WEARABLES_ENROLLMENTS_FILE` can map Open Wearables UUIDs to `{"patient_id":"...","clinic_id":"..."}`. New onboarding persists this mapping in PostgreSQL. The morning reconciliation currently processes the database enrollments; the optional legacy file mapping is webhook-only. Never add that file to the source export.

The imported observations do not establish verified wear hours or device clearance. Imported rows therefore retain unverified coverage and do not qualify for RPM transmission days or calibrated drift scoring. Acute flags and measurements remain available. A provider-specific, validated coverage source is needed before enabling wear-dependent scoring for those devices. This is deliberately visible, not replaced with fabricated hours.

The receiver accepts event windows up to 32 days. Import longer history in smaller windows. It refuses to overwrite a date owned by another ingestion source. Inspect 409 responses for identity/source conflicts and 410 for revoked sharing. Svix must retry temporary 502/503 responses. The scheduled morning pass also reconciles yesterday/today for database enrollments.

## Clinician authentication and production boundary

This is a single-clinic deployment. Do not reuse a database or deployment across unrelated clinics. Set `WINSLOW_AUTH_MODE=cognito`, `WINSLOW_PUBLIC_URL` to the HTTPS origin, and remove the demo date. Configure a Cognito public app client with authorization-code flow and PKCE, `openid profile` scopes, and `https://your-herald-health.example/auth/callback` as its callback. Enforce MFA in the user pool and add authorized staff to `winslow-clinicians`. Provision `custom:clinic_id` administratively to match `WINSLOW_CLINIC_ID`; do not allow client/self-service writes to that attribute or group membership.

Set `COGNITO_ISSUER` to `https://cognito-idp.us-east-2.amazonaws.com/POOL_ID`, `COGNITO_CLIENT_ID`, and `COGNITO_DOMAIN` to the hosted-login HTTPS origin. Supply a random `WINSLOW_SESSION_SECRET` of at least 32 characters. Browser sign-in validates signature, issuer, audience, expiry, token type, clinic and group before accessing clinician routes. Sessions last up to the ID-token lifetime; this version asks users to sign in again instead of silently refreshing. Update existing assigned clinician IDs to Cognito subject IDs so **My patients** matches authenticated users. The legacy daily-ingest/check-in routes become clinician-only in production; patient browsers use the new scoped check-in endpoint.

Put your clinic's reviewed authorization text in a private UTF-8 file and set `WINSLOW_CONSENT_FILE` to its path. The accepted text, content hash and time are stored with enrollment. The demo wording is not a HIPAA authorization template. Production operations still require an appropriate hosting agreement, clinical validation, audited access/retention procedures, backups, monitoring and a privacy/security review; these code paths are not compliance certification. Cognito's live login and vendor services were not connected during release testing.

## Run the morning clock

For a single-process local pilot, set `WINSLOW_SCHEDULER_ENABLED=true`, leave one Uvicorn worker running and restart. The clock follows `America/New_York`, including daylight saving:

- 06:30: preparation, reconciliation and scoring.
- 07:00: another reconciliation and morning notification handoff.
- 08:30: another reconciliation and catch-up notification handoff.

Set `WINSLOW_PREGENERATE_SUMMARIES=true` only after Bedrock is connected. The result records generation failures. Do not treat an AI summary as reviewed clinical documentation.

The local scheduler does not recover every trigger missed while the server was down. For AWS, use `aws/morning-pipeline.template.json` and the instructions in `aws/README.md`. EventBridge invokes Lambda; Lambda calls the protected API. EventBridge Scheduler cannot directly target an arbitrary HTTP URL. Keep the local scheduler disabled when the external clock is active.

Generate a random `WINSLOW_JOB_TOKEN` of at least 32 characters and store the same raw token in Secrets Manager for the Lambda. `POST /api/v1/jobs/run-daily-pipeline` accepts `{"phase":"prepare"}` (or `digest`/`catchup`) and an optional ISO `target_date`, with `Authorization: Bearer TOKEN`. The server chooses its configured clinic. Completed retries return the recorded result; partial retries return HTTP 503 and retain their progress. The catch-up phase processes later data independently. `POST /api/v1/jobs/dispatch-deliveries` uses the same job token.

## Email and SMS

By default no external messages are sent, and demo mode always disables sending. For production, configure the destination clinic email/phone, SES verified sender, AWS role permissions, Telnyx sender/API key, and a Fernet key in `WINSLOW_DELIVERY_KEY`. Generate a Fernet key locally with `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` and store it as a deployment secret. Keep that key stable while encrypted outbox rows exist. Then explicitly set `WINSLOW_DELIVERY_ENABLED=true`.

Clinician messages contain only a generic workspace notification and sign-in link, not patient names, readings, symptoms or small-cohort counts. SMS clinician notifications queue only when there is at least one action-required record. Patient invitation SMS contains its private access link. Outbox bodies are encrypted before storage. The local worker checks pending messages each minute; AWS dispatch runs every five minutes. **ACCEPTED** means provider acceptance, not confirmed inbox/device receipt. **FAILED** and **UNKNOWN** require operational review; unknown transport outcomes are not blindly resent. A process crash after provider acceptance but before database commit can still duplicate a message; this is not an exactly-once delivery guarantee. Delivery callbacks, automatic escalation and full operational audit history are not implemented.

## Verification included in this release

Run `python -m unittest discover -s tests -v` for the backend suite. The PostgreSQL integration case is skipped unless `WINSLOW_INTEGRATION_TESTS=true` and the database name contains `validation`. Use a separate disposable database; never use the live demo or a patient database for that test. It exercises real signatures, real PostgreSQL transactions, enrollment, consent, revocation, duplicate/retried webhook receipts, acute flags, check-in isolation, pipeline deduplication and encrypted message handoff with mocked provider responses. Tests do not prove actual device OAuth, Cognito login, Bedrock inference or message delivery.
