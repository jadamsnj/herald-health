# Herald Health wearable connectivity handoff

## Start here

The first goal is to see **one dated Apple Health reading in the right Herald Health patient record**. Continue at the webhook delivery test below. The Mac already passed the local Open Wearables API check, and private HTTPS routes were created. The first webhook test was blocked by the sender before it reached Herald Health.

### What is in this ZIP

| Folder | What it contains |
| --- | --- |
| `herald-health-python-v274/` | Ready-to-extract FastAPI backend, browser clinic and patient screens, v2.7.4 patches, database upgrades, test patients, tests, and Expo Companion app. The files are already merged. |
| `herald-health-v3.1/` | Next.js interface with the two build fixes, the optional scheduling extension, and `verify_v3_e2e.sh`. |
| `vendor/open-wearables-main.zip` | The original Open Wearables source archive used to check API behavior. Extract it separately to get the Docker project. |

The archive contains example settings. Set up your own `.env` and credentials on your machine. No live database, installed dependencies, signing keys, or local passwords are included. The user previously shared some local credentials in chat. Before sharing network access, replace any credentials that still match those values and use the replacements locally.

## How the two apps work together

1. **Herald Health** creates a private invitation. The patient opens it and agrees to share.
2. **Herald Health** asks **Open Wearables** for a user identity and prepares a short-lived pairing code.
3. The patient enters the code in the **Herald Health Companion** iPhone app. The phone shows Apple’s Health permissions. The Companion uploads the permitted readings to Open Wearables.
4. **Svix**, the Open Wearables webhook sender, sends Herald Health a signed message. The message tells Herald Health new data may be ready.
5. **Herald Health** verifies the signature, checks consent and the provider connection, and retrieves the matching readings from Open Wearables. The clinic can check the source and measured date in **Connections**.

Anyone running this on the original Mac should use the existing folders and database when continuing. Use the bundled synthetic seed scripts only for a new disposable demo database.

## Where the Mac test stopped

| Check | Result |
| --- | --- |
| Herald Health Python app | Started on `127.0.0.1:8017`. Clinic pages, invitation exchange, and consent returned HTTP 200 locally. |
| Open Wearables | Developer portal opened at `localhost:3000`. API answered on `127.0.0.1:8000`. Apple Health was enabled. The local API key check returned `200` and `True`. |
| Private HTTPS | Tailscale Serve reported two tailnet-only routes, port 443 to Herald Health on 8017 and port 8443 to Open Wearables on 8000. Keep the developer portal local. |
| Webhook | An endpoint was created and the user copied its signing secret. The first `connection.created` delivery showed “requests to this IP range are blocked.” Delivery after the proposed narrow Svix allowlist change is still unverified. |
| iPhone | Companion signing, on-device HealthKit permission, first dated reading, and disconnect remain to be tested. |

## Next steps

### 1. Get one webhook message through

Open the **Open Wearables** Terminal tab. In `backend/config/.env`, confirm `OUTGOING_WEBHOOKS_ENABLED=true`. Svix v1.101.0 can allow a single private IP address for local testing. Run `tailscale ip -4` on your Mac, or use the app's bundled CLI if the command is unavailable. Check that the Herald Health HTTPS hostname points to that Mac. If the private address block is the error you are resolving, add this setting with your own Mac address in place of the example:

```dotenv
SVIX_WHITELIST_SUBNETS='["100.64.0.1/32"]'
```

`/32` allows one IPv4 address. Keep that exception limited to the test machine. Recreate only Svix to pick up its setting:

```bash
docker compose up -d --no-deps --force-recreate svix-server
```

If the outgoing webhook switch was just changed, also recreate the API and worker:

```bash
docker compose up -d --no-deps --force-recreate app celery-worker
```

In **Chrome → Open Wearables → Webhooks**, open the existing endpoint. Its URL should be the **Herald Health** HTTPS address on port 443, plus `/api/v1/webhooks/open-wearables`. Use the endpoint's own **Signing secret** in Herald Health. If a new endpoint is created, copy that endpoint's secret to match it. For Apple Health, subscribe to `connection.created`, `connection.revoked`, `sleep.created`, `heart_rate.created`, and `heart_rate_variability.created`.

With Herald Health running, click **Send test** and check the newest item under **Deliveries**. A built-in sample can use a made-up user ID. Here is how to interpret the result:

| What you see | What to do |
| --- | --- |
| **200** | Herald Health accepted the signed message. A delivery-only event that Herald Health ignores for ingestion can return 200. |
| **409** with “no consented Herald Health enrollment” | Herald Health received and verified the signed test. Use the real invitation and pairing flow for the next check. |
| **401** with an invalid webhook signature | Match the endpoint's signing secret in Herald Health's `.env`, restart Uvicorn and send a fresh test. |
| **503** about configuration | Check that the Open Wearables URL, API key, and signing secret are present in Herald Health’s settings. |
| **IP range blocked, DNS error, or timeout** | Read **the new delivery’s** error. Check how Svix in Docker resolves and reaches the Herald Health hostname. Safari reachability alone checks a different path. Keep the demo private while troubleshooting. |

### 2. Confirm Herald Health uses the HTTPS settings

Edit the **Herald Health project’s** `.env` file. Replace the sample values with your own. Your iPhone and your Mac must be able to reach the private URLs. Keep the signing secret and API credentials on the server.

```dotenv
WINSLOW_PUBLIC_URL=https://your-mac.example.ts.net
OPEN_WEARABLES_URL=https://your-mac.example.ts.net:8443
OPEN_WEARABLES_API_KEY=replace_with_your_api_key
OPEN_WEARABLES_SDK_APP_ID=replace_with_your_app_id
OPEN_WEARABLES_SDK_APP_SECRET=replace_with_your_app_secret
OPEN_WEARABLES_WEBHOOK_SECRET=replace_with_your_endpoint_signing_secret
WINSLOW_MOBILE_PROVIDERS=apple
```

In the **Herald Health** Terminal tab, restart Uvicorn after editing. An earlier `export WINSLOW_PUBLIC_URL=...` takes precedence over `.env`. If it still points to localhost, run `unset WINSLOW_PUBLIC_URL` in that tab. Keep your test database connection intact. If you change the Open Wearables API's own public address, set `API_BASE_URL` in its backend config and recreate the API and worker as above.

### 3. Install Companion on the iPhone

On the Mac, use Xcode, CocoaPods, and a signing team that supports HealthKit. In the Herald Health project's `companion/.env.local`, set the two public address values:

```dotenv
EXPO_PUBLIC_WINSLOW_URL=https://your-mac.example.ts.net
EXPO_PUBLIC_OPEN_WEARABLES_URL=https://your-mac.example.ts.net:8443
```

The v2.7.4 package added dependencies beyond the bundled v2.7.3 lockfile. Run `npm install` in `companion/` to bring the lockfile up to date, then `npm test`. With a physical iPhone connected, run `npx expo prebuild --platform ios` and `npx expo run:ios --device`. Follow the signing and HealthKit steps in `companion/README.md`. Native phone build and delivery have yet to be verified.

### 4. Follow the patient path

1. Open Herald Health **Operations** over HTTPS. Choose a synthetic test patient and create a fresh private invitation.
2. On the iPhone, turn on Tailscale and open the invitation in Safari. Agree to the clinic's sharing terms. Tap **Connect Apple Health**.
3. Enter the pairing code in **Herald Health Companion**. Tap **Pair this phone**, then **Review permissions and sync**. Choose what to share on the iPhone's Health permissions screen.
4. In Herald Health **Connections**, confirm the first real dated reading appears under the correct patient and Apple Health source. A linked device with no reading is an intermediate result.
5. Test disconnect and stop sharing. Confirm a subsequent delivery does not import new readings after consent is withdrawn. Use a consenting internal participant and a test record. Handle any readings from the participant’s phone as private health data.

## Fresh setup, only if you are moving to another machine

- Extract `vendor/open-wearables-main.zip`. In `open-wearables-main/`, run `make init`, set an admin password in `backend/config/.env`, and run `docker compose up -d`. The bundled `make run` can report a missing cleanup service after the containers start. `docker compose ps` shows what is actually running.
- Use Python 3.12 and Docker Desktop for the Herald Health backend. In `herald-health-python-v274/`, create a virtual environment and install `requirements.txt`. Use a fresh PostgreSQL database with fictional data. Follow the backend README for database setup. For an existing test database, copy it first and run the needed upgrades, including `upgrade_v274.py`. Leave the main demo database out of automated test runs.
- Create your own Open Wearables API key and SDK application in **Settings → Credentials**. Enable **Apple Health** in **Settings → Providers**.
- Start Uvicorn on `127.0.0.1:8017` for the Python-only path. For the optional Next.js interface follow its README and verifier, which expect FastAPI on 8002 and Next.js on 3000 by default. Open Wearables already uses port 3000 for its developer portal, so use separate ports or separate runs when using both interfaces.

## Engineering notes

- The bundle preserves the v2.7.4 overlay we verified. The disposable PostgreSQL run passed **42 of 44** cases. The two failing assertions expect the older outreach SQL and the older handling of lb in weight feeds. The **11 Companion tests** and the corrected **v3.1 production build** passed. The invitation, consent, and check-in flow also passed in an isolated browser session. These results cover synthetic data.
- The supplied v2.7.4 overlay uses a process-local retry counter for aggregate-only webhook payloads. The earlier v2.7.3 reliability branch used persistent PostgreSQL receipts for this. It also had coordinated per-patient locking and clean empty history handling. Compare those changes before promoting the overlay to a shared deployment.
- The BLE parsers, helper modules, and mobile intake endpoints are included. Connecting the Bluetooth helpers to the Companion screen and verifying actual cuffs or a band still require dedicated work. The Apple Health path uses the separate HealthKit SDK flow.
- A deployed clinic needs its authentication and privacy settings reviewed. Keep unauthenticated demo mode limited to the private synthetic test.

### Where to look in the code

- `patient_access.py`, `device_registry.py`, `mobile_pairing.py` — invitation, consent, provider visibility, and phone pairing.
- `companion/App.js`, `companion/flow.mjs` — phone pairing and HealthKit sync.
- `wearables_bridge.py`, `wearable_observations.py`, `source_readings.py`, `source_monitoring.py` — webhook signature, source-specific data, and clinic status.
- `mobile_companion_ingest.py`, `companion/bleVitalsParser.mjs`, `companion/bleSyncService.mjs` — Bluetooth and mobile intake groundwork.
- `herald-health-v3.1/web-v3/src/app/connect/page.tsx` — the Next.js patient portal.
