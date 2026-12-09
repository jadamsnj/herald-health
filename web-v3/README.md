# Herald Health v3.1 — Authenticated Patient Flow & Clinical Command Center

## What Changed from v3.0 to v3.1 (Addressing Code Review Feedback)

1. **Authenticated Patient Portal (`/connect`) Wired to `patient_access.py`:**
   - Removed the hard-coded `pat_01_drift` submission and local consent boolean.
   - Exchanges `#token=...` invitation fragments via `POST /api/v1/onboarding/exchange` to establish the 7-day `HttpOnly` `winslow_patient` session cookie (`Path=/api/v1/patient`), then strips the token from the browser URL bar.
   - Loads `first_name`, `clinic`, `consent_text`, `consent_version`, `consented`, `connections`, `source_monitoring`, and `checkin_received` from `GET /api/v1/patient/session`.
   - Posts explicit authorization (`{ accepted: true, version }`) to `POST /api/v1/patient/consent` before unlocking check-ins and wearable connections.
   - Posts scoped daily check-ins to `POST /api/v1/patient/check-in` with **zero client-supplied `patient_id`** and strict schema validation (`CHILLS` / `SORE_THROAT`, `ALCOHOL` / `HARD_WORKOUT`).
   - Wires live provider discovery (`GET /api/v1/patient/providers`), cloud OAuth (`POST /api/v1/patient/device-link`), 10-minute single-use Companion pairing codes (`POST /api/v1/patient/mobile-pairing`), connection verification (`POST /api/v1/patient/refresh-connections`), 21-day history import (`POST /api/v1/patient/import-history`), and sharing revocation (`POST /api/v1/patient/revoke`).
   - Visiting `/connect` without an active session cookie now prompts for a private clinic invitation link (with an explicitly labeled, read-only UI layout preview option that never writes fake patient records).

2. **Same-Origin Proxy Alignment (`next.config.mjs`) & Live `/operations` Invitations:**
   - `next.config.mjs` proxies `/api/v1/:path*` and `/auth/:path*` on the same origin (`http://localhost:3000`) so `workspace_auth.check_origin()` and `SameSite=Lax; Path=/api/v1/patient` cookies work seamlessly without weakening CSRF or cookie scoping.
   - `/operations` now calls `GET /api/v1/operations`, `POST /api/v1/onboarding/invite` (supporting both existing patients and new adult enrollments), and `POST /api/v1/operations/preferred-provider`.

3. **Clinician Endpoint Schema Parity & Automated Verification (`verify_v3_e2e.sh`):**
   - Aligned `OutreachAndPlanDrawer.tsx` with `POST /api/v1/outreach/attempts` (`NO_ANSWER` / `VOICEMAIL` + UUID) and `POST /api/v1/doctor/patients/{id}/monitoring-plan` (`resting_hr`, `hrv`, `respiratory_rate`, `oxygen_saturation`, `sleep`, `steps`).
   - Replaced Tailwind v4-only utility names (`backdrop-blur-xs`, `shadow-xs`) with Tailwind v3.4 classes (`backdrop-blur-sm`, `shadow-sm`) and avoided `useSearchParams()` prerender bailouts for clean `npm run build` compilation.
   - Added `./verify_v3_e2e.sh` to run `npm run build` plus a full automated `curl` cookie-jar smoke test (`invite -> exchange -> session -> consent -> check-in`) on macOS.

---

## Run & Verify End-to-End on macOS

1. **In your `winslow-v2/.env`**, ensure `WINSLOW_PUBLIC_URL=http://localhost:3000` (matching the Next.js port) and start FastAPI on port `8002`:
   ```sh
   cd /path/to/winslow-v2
   .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8002
   ```

2. **Run the automated build & end-to-end verification script** from `herald-health-v3.1/`:
   ```sh
   chmod +x verify_v3_e2e.sh
   ./verify_v3_e2e.sh
   ```

3. **Or run interactively in dev mode:**
   ```sh
   cd web-v3
   cp .env.example .env.local
   npm install
   npm run dev
   ```
   Open `http://localhost:3000/operations`, click **Create 24h Private Invitation**, and open the generated `http://localhost:3000/connect#token=...` link in a private/incognito browser window.
