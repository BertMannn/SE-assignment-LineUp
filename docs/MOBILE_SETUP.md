# Mobile behavior and device checks

LineUp checks for a saved session, then opens Sign in or the current account's role shell. **Backend health** remains available as a development diagnostic from either shell and before sign-in. Safe-area insets use the native module included in Expo Go on iOS and Android. [Expo SDK 58 safe-area documentation](https://docs.expo.dev/versions/v58.0.0/sdk/safe-area-context/)

## Open in Expo Go

Follow the [README](../README.md#3-trust-https-and-sign-in) to start Expo Go and verify an authenticated session. For online startup, if Expo Go requests authentication, run `node node_modules/expo/bin/cli login` from `mobile/` and use the same Expo account on the device. Record the device OS and Expo Go version when testing.

- If an online manifest request fails because Expo services are unreachable, restart Metro using [offline mode](../README.md#3-trust-https-and-sign-in).
- If `npm ci --engine-strict` reports a version mismatch, check `node --version` and `npm --version` in the same terminal. Put the [pinned versions](TOOLCHAIN.md#runtime-versions) on PATH and retry.

## Verify the health screen

`EXPO_PUBLIC_API_BASE_URL` is public and bundled into the app. It accepts an HTTPS origin with an optional port and optional trailing slash. Enter it in ignored `mobile/.env` or set it in the shell that starts Expo. Leave it unset to verify the missing-configuration message. Use `https://lineup.example.invalid` to verify the failure and **Retry** states without a reachable backend. Reload the app after an environment change so Metro can embed the new value. The probe calls the unversioned `GET /health`, omits credentials, rejects redirects, expects HTTP 200 with `{"status":"ok"}`, and times out after eight seconds. Device launch checks Metro connectivity. P2.06 supplies the TLS proxy and P2.07 verifies trusted HTTPS from the phone. [Expo public environment variables](https://docs.expo.dev/guides/environment-variables/)

## Mobile authentication and session storage

The sign-in form accepts both roles. **Create a player account** registers an email and a 15–128 character password, then returns to Sign in with a confirmation. Login accepts a nonempty password of up to 128 characters. The forms pass email and password characters through unchanged. After login, players see **Discover**, managers see **Venue** and its publication entry point, and both have **Account** with a sign-out action. The backend remains responsible for authorization.

The client uses `expo/fetch` with the validated HTTPS origin and fixed registration, login and account paths. It omits cookies, rejects redirects, bounds each request and body read to eight seconds, and validates the response before using it. It translates known API error codes to fixed English messages. No raw API errors, passwords or tokens are sent to logs or telemetry. [API contracts](API_CONTRACTS.md)

LineUp pins SecureStore 58.0.4. Expo Go includes the SecureStore native module for SDK 58. LineUp stores one token record with its normalized HTTPS origin and estimated expiry. It stores passwords and account roles only as needed in memory. A record for another origin is ignored and a subsequent login replaces it. The iOS keychain item is accessible when the device is unlocked and remains device-only. iOS Keychain data can survive reinstall, while Android's encrypted entry is lost on uninstall and excluded from backup. The app always revalidates the token before restoring navigation. [Expo SDK 58 SecureStore behavior](https://docs.expo.dev/versions/v58.0.0/sdk/securestore/)

The session controller serializes native storage operations and ignores superseded requests. Startup, a return to the foreground and the estimated expiry trigger a current-account check. Role changes delivered by the backend update the shell. The expiry timer schedules a check and the backend decides whether the token is still valid. Temporary network, TLS or server failures keep the saved token and show **Retry session check** without opening the role shell. An approved invalid-authentication response removes the token. Sign out clears the in-memory session immediately, cancels requests and queues deletion after any pending write. If deletion fails, retry before closing the app. A failed native deletion can leave the token available to a fresh launch until removal or expiry. Local logout leaves an existing server token valid until its original expiry.

Run `npm test` from `mobile/` for the HTTP client, session, role navigation and health checks. The request and SecureStore adapters are mocked in this suite. On 8 December 2026, the operator verified physical iPhone authentication over trusted HTTPS, SecureStore restoration after a full Expo Go restart, logout across restart and manual recovery from a connection failure. [Automated checks](TESTING.md#run-the-automated-checks) · [P3.04 physical-device evidence](EXPO_HTTPS_VERIFICATION.md#p304-device-evidence)

## Discover and inspect activities

Sign in as a Player and open **Discover**. The app preserves the backend's Available-only ordering. Use **Apply filters** to combine sport, location and Copenhagen date, or **Clear filters** to reset. **Refresh activities** checks the active filter again. Empty results, connection failures and validation feedback appear in English. [Activity API](API_CONTRACTS.md#activity-and-venue-modules)

Tap a card to fetch its current details. The detail screen shows Copenhagen time with UTC offsets, exact DKK prices, participant limits and counts, confirmation status, and enrollment availability. A stale card can open with updated availability, and **Back to Discover** refreshes the prior filter. **Join activity** is available for eligible activities when an owned simulated method is selected. [iPhone checklist](EXPO_HTTPS_VERIFICATION.md#p503-iphone-discovery-checkpoint)

Foreground session checks hide activity data and cancel pending discovery reads. For the same verified Player, the filter and selected activity stay in memory and the visible screen refreshes. Sign-out, account changes, and role changes clear the discovery state. Discovery uses the account's existing HTTPS transport and Bearer session. [P5.03 test evidence](TESTING.md#p503-mobile-discovery)

## Publish from the Venue tab

**Venue** loads the manager's current location and authorized courts from `GET /api/v1/me/venue`. The manager picks a court or field, enters a lowercase sport slug, and enters the start, end and both deadlines as Copenhagen dates and times. The scheduled start date is the activity date. Each time has its own date, so midnight spans and earlier deadlines are supported. Venue sports are descriptive. The form checks participant limits and converts decimal DKK text into integer minor units without rounding. A decimal point or comma can separate up to two fractional digits.

The form uses `Intl.DateTimeFormat` for `Europe/Copenhagen` and verifies that the runtime applies the zone rules before accepting times. It rejects the spring gap, asks which occurrence to use during the repeated autumn hour, and compares UTC instants for duration and deadline checks. Review shows the venue, selected court, schedule with offsets, limits and price. Only **Publish now** sends the reviewed nine fields to `POST /api/v1/activities`. The confirmation screen uses the validated HTTP 201 response, including Pending confirmation and the returned enrollment availability. [Activity API contract](API_CONTRACTS.md#activity-and-venue-modules)

The session controller alone supplies the Bearer token and aborts protected requests when the session is superseded. On foreground revalidation it holds the draft, review, feedback and confirmation privately in memory. The screen reveals this state only after the current account and assigned venue are verified again and the relevant court remains authorized. Sign-out, revoked authentication, account or role changes, and loss of venue or court authority clear the protected state. A slot conflict or validation rejection keeps the entered values. An unavailable court triggers a venue refresh. A timeout, interrupted request, unexpected response or publication `503` can leave the result unknown. The app asks the manager to check with the venue before trying again, and publication POSTs are never replayed automatically.

P4.03 covers FR-04, FR-09–FR-11, FR-47–FR-49, NFR-10–NFR-11, UC-05 and ADR-001. The operator verified physical iPhone publication, native Copenhagen timezone behavior and the corrected form and review lifecycle. Foreground revalidation can return the form to the top while preserving its values. Physical Android execution remains unverified. [P4.03 iPhone checkpoint](EXPO_HTTPS_VERIFICATION.md#p403-iphone-publication-checkpoint)

## Physical-device evidence

At the P2.05 checkpoint, the project owner verified LineUp on a physical iPhone running iOS 27.2 and Expo Go 58.0.5, connected over Metro LAN to the Windows development host. LineUp opened to **Discover**, both tabs worked, missing configuration displayed the expected message, and an unreachable HTTPS origin displayed **Unable to reach the backend over HTTPS.** **Retry** worked without crashing. The owner captured three screenshots. P2.07 subsequently verified trusted backend HTTPS on the iPhone 17. Android physical-device execution remains pending. [P2.07 device evidence](EXPO_HTTPS_VERIFICATION.md#expo-go-evidence)

Use the [local HTTPS guide](LOCAL_HTTPS.md) to prepare the iPhone and set its API origin.

## Simulated payment methods

Sign in as a Player and open **Account → Payment methods**. The app lists owned simulated methods in registration order. Use **Register simulated method** to create a method and tap a listed method to select it. Selection stays in memory for the current Player and is reconciled against the refreshed list after a successful session check. Sign-out, account changes, and role changes clear it.

If registration has an uncertain outcome, the app refreshes the list without resending the POST. If that refresh fails, use **Refresh methods**. Registration becomes available again after a successful refresh. Check for the earlier method before choosing whether to register another. The screen collects no card information and processes no real payments. [Approved Payment API](API_CONTRACTS.md#payment-module) · [iPhone checkpoint](EXPO_HTTPS_VERIFICATION.md#p603-iphone-payment-methods-checkpoint)
