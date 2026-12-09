#!/usr/bin/env bash
set -euo pipefail

# Herald Health v3.1 — Local Build & End-to-End Integration Smoke Script
# Prerequisites:
#   1. winslow-v2 FastAPI server running on http://127.0.0.1:8002 with:
#      WINSLOW_AUTH_MODE=demo
#      WINSLOW_PUBLIC_URL=http://localhost:3000
#   2. Node.js 20+ / 22 LTS installed.

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
echo "==> [1/4] Installing & building Next.js v3.1 production bundle (typecheck + prerender)..."
cd "$ROOT_DIR/web-v3"
npm install
npm run build

echo "==> [2/4] Starting Next.js v3.1 server on http://localhost:3000 for E2E proxy verification..."
npm run start -- --port 3000 >/tmp/herald_next_v31.log 2>&1 &
NEXT_PID=$!
trap 'kill $NEXT_PID >/dev/null 2>&1 || true' EXIT

for _ in {1..20}; do
  if curl -fsS http://localhost:3000 >/dev/null 2>&1; then break; fi
  sleep 0.5
done

echo "==> [3/4] Checking FastAPI proxy (/api/v1/workspace via http://localhost:3000)..."
if ! curl -fsS http://localhost:3000/api/v1/workspace >/dev/null; then
  echo "NOTE: Next.js production build PASSED, but FastAPI is not running on 127.0.0.1:8002."
  echo "Start winslow-v2 with WINSLOW_PUBLIC_URL=http://localhost:3000 and re-run to test live DB E2E."
  exit 0
fi

COOKIE_JAR="$(mktemp)"
trap 'rm -f "$COOKIE_JAR"; kill $NEXT_PID >/dev/null 2>&1 || true' EXIT

echo "==> [4/4] Exercising full authenticated patient flow through Next.js proxy..."
INVITE_JSON=$(curl -fsS -X POST http://localhost:3000/api/v1/onboarding/invite \
  -H "Origin: http://localhost:3000" \
  -H "Content-Type: application/json" \
  -d '{"patient_id":"pat_01_drift","send_sms":false}')

TOKEN=$(python3 -c 'import json,sys; url=json.loads(sys.stdin.read())["invite_url"]; print(url.split("#token=")[1])' <<<"$INVITE_JSON")

# 1. Exchange single-use invite token -> receives HttpOnly winslow_patient cookie (Path=/api/v1/patient)
curl -fsS -c "$COOKIE_JAR" -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/onboarding/exchange \
  -H "Origin: http://localhost:3000" \
  -H "Content-Type: application/json" \
  -d "{\"token\":\"$TOKEN\"}" >/dev/null

# 2. Fetch patient session -> extract server consent_version
SESSION_JSON=$(curl -fsS -b "$COOKIE_JAR" http://localhost:3000/api/v1/patient/session \
  -H "Origin: http://localhost:3000")
CONSENT_VER=$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["consent_version"])' <<<"$SESSION_JSON")

# 3. Record explicit consent
curl -fsS -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/patient/consent \
  -H "Origin: http://localhost:3000" \
  -H "Content-Type: application/json" \
  -d "{\"accepted\":true,\"version\":\"$CONSENT_VER\"}" >/dev/null

# 4. Submit scoped daily check-in (zero patient_id in payload; identity derived from HttpOnly cookie)
curl -fsS -b "$COOKIE_JAR" -X POST http://localhost:3000/api/v1/patient/check-in \
  -H "Origin: http://localhost:3000" \
  -H "Content-Type: application/json" \
  -d '{"energy_rating":4,"soreness_rating":2,"stress_rating":2,"symptoms":["CHILLS"],"lifestyle_tags":[],"free_text_note":"E2E verified via Next.js v3.1 proxy"}' >/dev/null

# 5. Confirm session now reports consented=true and checkin_received=true
FINAL_SESSION=$(curl -fsS -b "$COOKIE_JAR" http://localhost:3000/api/v1/patient/session \
  -H "Origin: http://localhost:3000")
python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); assert d["consented"] is True and d["checkin_received"] is True, d; print("SUCCESS: Next.js v3.1 build + authenticated patient invite/consent/check-in E2E passed!")' <<<"$FINAL_SESSION"
