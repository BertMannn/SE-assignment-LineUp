# Mobile setup

LineUp checks for a saved session, then opens Sign in or the current account's role shell. **Backend health** remains available as a development diagnostic from either shell and before sign-in. Safe-area insets use the native module included in Expo Go on iOS and Android. [Expo SDK 58 safe-area documentation](https://docs.expo.dev/versions/v58.0.0/sdk/safe-area-context/)

## Open in Expo Go

From the repository root in PowerShell, with Node.js 22.23.5 and npm 11.17.0 active:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
node node_modules/expo/bin/cli start --go --lan
```

If Expo Go requests authentication, run `node node_modules/expo/bin/cli login` and use the same Expo account on the iPhone. Connect both devices to the same Wi-Fi and scan the Metro QR code. On an installation without a saved session, LineUp opens **Sign in**. Tap **Backend health** for the diagnostic. Record the device OS and Expo Go version when testing. [Expo Go device setup](https://docs.expo.dev/get-started/start-developing/#open-the-app-on-your-device)

## Verify the health screen

`EXPO_PUBLIC_API_BASE_URL` is public and bundled into the app. It accepts an HTTPS origin with an optional port and optional trailing slash. Enter it in ignored `mobile/.env` or set it in the shell that starts Expo. Leave it unset to verify the missing-configuration message. Use `https://lineup.example.invalid` to verify the failure and **Retry** states without a reachable backend. Reload the app after an environment change so Metro can embed the new value. The probe calls the unversioned `GET /health`, omits credentials, rejects redirects, expects HTTP 200 with `{"status":"ok"}`, and times out after eight seconds. Device launch checks Metro connectivity. P2.06 supplies the TLS proxy and P2.07 verifies trusted HTTPS from the phone. [Expo public environment variables](https://docs.expo.dev/guides/environment-variables/)

## Mobile authentication and session storage

The sign-in form accepts both roles. **Create a player account** registers an email and a 15–128 character password, then returns to Sign in with a confirmation. Login accepts a nonempty password of up to 128 characters. The forms pass email and password characters through unchanged. After login, players see **Discover**, managers see **Venue**, and both have **Account** with a sign-out action. Discover and Venue are placeholders. The backend remains responsible for authorization.

The client uses `expo/fetch` with the validated HTTPS origin and fixed registration, login and account paths. It omits cookies, rejects redirects, bounds each request and body read to eight seconds, and validates the response before using it. It translates known API error codes to fixed English messages. No raw API errors, passwords or tokens are sent to logs or telemetry. [API contracts](API_CONTRACTS.md)

Expo SDK 58 includes SecureStore 58.0.3 in Expo Go. LineUp stores one token record with its normalized HTTPS origin and estimated expiry. It stores passwords and account roles only as needed in memory. A record for another origin is ignored and a subsequent login replaces it. The iOS keychain item is accessible when the device is unlocked and remains device-only. iOS Keychain data can survive reinstall, while Android's encrypted entry is lost on uninstall and excluded from backup. The app always revalidates the token before restoring navigation. [Expo SDK 58 SecureStore behavior](https://docs.expo.dev/versions/v58.0.0/sdk/securestore/)

The session controller serializes native storage operations and ignores superseded requests. Startup, a return to the foreground and the estimated expiry trigger a current-account check. Role changes delivered by the backend update the shell. The expiry timer schedules a check and the backend decides whether the token is still valid. Temporary network, TLS or server failures keep the saved token and show **Retry session check** without opening the role shell. An approved invalid-authentication response removes the token. Sign out clears the in-memory session immediately, cancels requests and queues deletion after any pending write. If deletion fails, retry before closing the app. A failed native deletion can leave the token available to a fresh launch until removal or expiry. Local logout leaves an existing server token valid until its original expiry.

Run `npm test` from `mobile/` for the HTTP client, session, role navigation and health checks. The request and SecureStore adapters are mocked in this suite. On 8 December 2026, the operator verified physical iPhone authentication over trusted HTTPS, SecureStore restoration after a full Expo Go restart, logout across restart and manual recovery from a connection failure. [CI checks](CI_CHECKS.md) · [P3.04 physical-device evidence](EXPO_HTTPS_VERIFICATION.md#p304-device-evidence)

## Physical-device evidence

The project owner verified LineUp on a physical iPhone running iOS 27.2 and Expo Go 58.0.5, connected over Metro LAN to the Windows development host. LineUp opened to **Discover**, both tabs worked, missing configuration displayed the expected message, and an unreachable HTTPS origin displayed **Unable to reach the backend over HTTPS.** **Retry** worked without crashing. The owner captured three screenshots. P2.07 subsequently verified trusted backend HTTPS on the iPhone 17. Android physical-device execution remains pending. [P2.07 device evidence](EXPO_HTTPS_VERIFICATION.md#expo-go-evidence)

Use the [local HTTPS guide](LOCAL_HTTPS.md) to prepare the iPhone and set its API origin.
