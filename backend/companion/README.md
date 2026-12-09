# Herald Health Companion pilot

The patient uses the private clinic invitation to authorize sharing, then enters a short-lived code in the installed phone app. The phone requests read permission for heart rate and sleep. Open Wearables processes phone uploads and Herald Health imports dated summaries through its existing signed webhook and morning reconciliation.

## Prepare the clinic

1. Deploy Herald Health and Open Wearables on phone-reachable HTTPS origins. Use a synthetic test patient. Run the Herald Health upgrade in the main README.
2. In Open Wearables, enable the Apple Health or Health Connect provider and create an SDK application under **Settings → Credentials → SDK Applications**. In the Herald Health server environment set `OPEN_WEARABLES_SDK_APP_ID` and `OPEN_WEARABLES_SDK_APP_SECRET`. The existing API key, Svix signing secret and webhook subscription are also required. Only the server uses those credentials.
3. Build the companion for that clinic. Set these two public addresses in `companion/.env.local` on the build Mac, using your own domains.

```dotenv
EXPO_PUBLIC_WINSLOW_URL=https://clinic.example.org
EXPO_PUBLIC_OPEN_WEARABLES_URL=https://wearables.example.org
```

4. Assign clinic-controlled app identifiers in `app.json` for signing and installation. Use distinct app identities for different deployments so stored phone credentials stay isolated. After the pilot build is installed, set `WINSLOW_MOBILE_PROVIDERS=apple` or `health_connect`, or both separated by a comma, on the Herald Health server and restart it. An empty setting keeps the option hidden. A phone can open its native health permissions only inside an installed native build.

## Build on a Mac

Install Node.js 22 LTS (22.11 or newer), Git and the native tools for your platform. From the Herald Health project directory:

```sh
cd companion
npm ci
npm test
```

**iPhone.** Install Xcode and CocoaPods, choose an Apple Developer team with the HealthKit capability and connect an iPhone. Generate the Xcode project and install the dependencies.

```sh
npx expo prebuild --platform ios
npx expo run:ios --device
```

If Xcode requests signing, open the generated workspace under `ios/`, select your team under **Signing & Capabilities**, confirm HealthKit and Background Delivery, then build for the connected phone.

**Android.** Install Android Studio, Android SDK 36 and JDK 17. The pinned React Native SDK uses the Open Wearables Android 0.11.2 library from Maven Local. In a separate folder on the build machine, prepare it once:

```sh
git clone --branch v0.11.2 https://github.com/the-momentum/open_wearables_android_sdk.git
cd open_wearables_android_sdk
./gradlew publishToMavenLocal
```

Return to the `companion` directory, enable USB debugging and connect an Android phone with Health Connect available. Herald Health selects Health Connect explicitly. The Expo plugin sets Maven Local in the generated Android project.

```sh
npx expo prebuild --platform android
npx expo run:android --device
```

## Verify with a test participant

1. In Herald Health create an invitation for a test patient. On the phone open it, accept the clinic authorization and choose **Connect Apple Health** or **Connect Health Connect**.
2. Copy the code into Herald Health Companion and tap **Pair this phone**. The code lasts ten minutes. A new code replaces the previous one for that patient and platform.
3. Tap **Review permissions and sync**. The SDK requests up to 21 days of history for the chosen data types. The OS controls permission and background timing. On Android partial permission can still allow a sync. Apple does not report which read permissions the patient granted.
4. In the invitation tap **Check connection status**, then check the latest dated reading in the clinic’s Connections page and its source in the daily ledger. A local pairing or a granted permission alone is insufficient evidence of delivery.
5. Tap **Disconnect this phone** to stop local syncing and remove the provider connection. A failed remote disconnect keeps the session for retry. **Stop future sharing** in the Herald Health portal independently stops imports to Herald Health and cancels unused pairing codes. To remove OS permissions, use Apple Health or Health Connect settings. Check both sides before reusing a test phone.

The supplied source was exercised with the documented SDK contract, a disposable PostgreSQL database, synthetic signed deliveries and Expo platform bundling. Native compilation, device signing, OS permission prompts, background delivery, account reconnection and disconnect need confirmation on supported phones. The direct Bluetooth band requires its own device protocol or manufacturer SDK.
