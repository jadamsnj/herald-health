# Real-device test: iPhone, Apple Watch, WHOOP and a Bluetooth cuff

This is the script for the first test on real hardware, from installing the app to seeing the patient on the clinician's worklist. Follow it step by step. You do the physical steps. Herald's **Device test** page (under **More → Device test**) checks each step from the server side and refreshes every 15 seconds.

A step turns green only when Herald has received the data that proves it. A granted permission or a paired phone doesn't count on its own.

Use a **synthetic test patient**, such as "Test Patient One". Use your own devices, but no real patient's data.

## What you need

| Item | Notes |
|---|---|
| iPhone (iOS 17 or newer) | Signed in to the Apple ID that will be the TestFlight tester |
| Apple Watch paired to that iPhone | Worn for at least one night before the test, so sleep, resting HR and HRV exist |
| WHOOP band and a WHOOP account | The WHOOP account is created in the WHOOP mobile app |
| Bluetooth blood pressure cuff | One that uses the standard Bluetooth Blood Pressure profile (GATT service 0x1810), for example an Omron with Bluetooth or an A&D UA-651BLE. Cuffs that only sync through their own app don't work for this step; their readings can still reach Herald through Apple Health. |
| A Mac with Node.js 22 | Only to start the cloud build. Xcode isn't needed because EAS builds in the cloud. |
| Apple Developer Program membership ($99/year) | The account needs the HealthKit capability |
| A staging Herald deployment on HTTPS | Herald, Open Wearables and the web app, per `docs/deploy-runbook.md` |

## Part A: one-time setup (about 1 to 2 hours)

### A1. Server settings
On the staging deployment, check that these are set (see `docs/api-workflows.md`):
- `WINSLOW_PUBLIC_URL`: the clinic web address
- `OPEN_WEARABLES_URL`, `OPEN_WEARABLES_API_KEY`, `OPEN_WEARABLES_WEBHOOK_SECRET`
- `OPEN_WEARABLES_SDK_APP_ID`, `OPEN_WEARABLES_SDK_APP_SECRET`: from Open Wearables **Settings → Credentials → SDK Applications**
- `WINSLOW_MOBILE_PROVIDERS=apple`

Then run `python check_wearable_setup.py` on the server. It should report every check as passing.

### A2. WHOOP developer app
1. Create a WHOOP account in the WHOOP mobile app if you don't have one.
2. Sign in at https://developer-dashboard.whoop.com/ and create a Team, then an App.
3. Set the redirect URI to the Open Wearables address: `https://<open-wearables-domain>/api/v1/oauth/whoop/callback`.
4. Select these scopes: `offline read:cycles read:sleep read:recovery read:workout read:body_measurement read:profile`.
5. Put the Client ID and Secret in Open Wearables as `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET`, then restart it.
6. Optional: under **Webhooks**, add `https://<open-wearables-domain>/api/v1/providers/whoop/webhooks` with payload version v2.
7. In Herald, go to **Admin → Clinic network** and check that WHOOP is among the allowed devices.

### A3. Build the iPhone app and send it to TestFlight
From the repository on the Mac:

```sh
cd backend/companion
npm ci && npm test                 # 16 tests should pass
npm install -g eas-cli
eas login                          # your Expo account
eas init                           # links the app to an Expo project (adds the project id to app.json)

# Point the app at the staging servers (public values; nothing secret here)
eas env:set --name EXPO_PUBLIC_WINSLOW_URL --value https://<herald-domain> --environment preview --visibility plaintext
eas env:set --name EXPO_PUBLIC_OPEN_WEARABLES_URL --value https://<open-wearables-domain> --environment preview --visibility plaintext

# Build in the cloud and upload to TestFlight (the "testflight" profile in eas.json)
eas build --platform ios --profile testflight --auto-submit
```

- On the first build, EAS asks to sign in to your Apple Developer account. Let it create the certificates and provisioning profile.
- If it asks about capabilities, keep HealthKit and Background Delivery turned on.
- If the bundle id `com.heraldhealth.companion` is already taken, change `ios.bundleIdentifier` in `app.json` to one your team owns.
- Apple processing usually takes 5 to 10 minutes. When it finishes, go to App Store Connect, open your app, then **TestFlight**. Add yourself to an internal group, open the invite on the iPhone and install from TestFlight.

### A4. Create the test patient
In Herald, go to **Patients**, add **Test Patient One** with your own mobile number, then open **More → Device test** and choose that patient. Every step should be gray or amber.

## Part B: the test (about 30 minutes, plus the overnight check)

Keep the Device test page open on a computer while you go.

| # | You do | Device test page should show | If not |
|---|---|---|---|
| 1 | On the patient's chart, send the invitation. Open the text on the iPhone. | **Invitation sent and opened** turns green | Check the phone number and the SMS settings |
| 2 | In the invitation, read and accept the consent | **Consent to share accepted** turns green | Make sure you tapped Accept, not only opened the page |
| 3 | In the invitation, choose **Connect Apple Health**. Copy the code, open Herald Companion, paste it and tap **Pair this phone** | **iPhone paired** turns green; **Apple Watch first data** stays amber (correct: pairing isn't delivery) | Codes last 10 minutes; get a new one |
| 4 | Tap **Review permissions and sync**. Allow every Health category in the iOS sheet | Within about an hour, **Apple Watch: first data received** turns green with about 21 days | Keep the iPhone unlocked on Wi-Fi with the app open for a few minutes. In the app, tap **Check what my clinic received** |
| 5 | In the invitation, choose **Connect WHOOP** and sign in to WHOOP | **WHOOP account connected** turns green | Check the WHOOP redirect URI (A2.3) |
| 6 | Wait for WHOOP's first sync (minutes to an hour) | **WHOOP: first data received** turns green | Confirm the WHOOP app has synced the band today |
| 7 | Take a cuff reading. Within a minute, tap **Sync blood pressure cuff** in Companion (allow Bluetooth the first time) | **Bluetooth cuff reading received** turns green with your numbers | Put the cuff in pairing mode and hold it next to the phone. Check that the cuff uses the standard Bluetooth BP profile |
| 8 | On the Device test page, tap **Run scoring now** | **Scored for the 7 AM worklist** turns green | Needs the data steps first |
| 9 | Open **Patients**, then the test patient's chart | **Visible to the care team** turns green; the chart shows home BP, resting HR, HRV and sleep | |
| 10 | Next morning at 7 AM | The worklist email, text and web notification arrive, and the patient appears on the Worklist if they need attention | Check the digest subscription in Settings |

**Pass:** all steps are green, and step 10 arrives on time. Take a screenshot of the Device test page and the Worklist.

### Optional checks while you're there
- **Patient view:** in the invitation link (the patient portal), **Home** shows this week's BP and sleep in plain language.
- **Spanish:** on the patient's chart, set language to Español. The portal, the questionnaires and the Companion app (tap Español) switch.
- **Disconnect:** in Companion, tap **Disconnect this phone**, then in the portal tap **Stop future sharing**. The Device test page shows **Consent** as stopped. Reconnect before the next test.

## What this test can't prove on its own
- **Background delivery over several days.** Leave the phone alone for 3 days, then check that the Apple Watch latest sync keeps advancing without opening the app.
- **Very high reading paging.** Don't fake a dangerous reading on a real person. Paging is covered by the automated tests (`test_e2e_apple_watch`).

## Automated coverage
The same path runs in CI with synthetic data:
- `test_e2e_apple_watch` covers invite, consent, pairing, 21 days of watch data, cuff readings through the Companion, alerts, worklist and portal. It ends by checking that the Device test page reports every step as passed.
- `test_e2e_definition_of_done` does the same for WHOOP.
- `deviceCheck.test.mjs` covers the app's **Check what my clinic received** and cuff-sync messages.
