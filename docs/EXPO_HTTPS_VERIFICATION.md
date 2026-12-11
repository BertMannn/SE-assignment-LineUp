# P2.07 Expo HTTPS verification

This evidence supports the local mobile transport check in [P2.07](IMPLEMENTATION_PLAN.md#phase-2--application-foundation) and NFR-04. Authentication traffic has its own check in P3.04.

## Host preparation

| Item | Observed on 4 December 2026 |
|---|---|
| Windows host | Docker Desktop Linux engine 27.5.1, Compose v2.32.4-desktop.1 |
| Development stack | `se-assignment-lineup`, Caddy 2.11.9, PostgreSQL 18.7 and FastAPI healthy |
| HTTPS origin | `https://192.168.0.205:8443`, using the Windows Wi-Fi IPv4 observed for this run |
| LAN publication | Caddy TCP 8443 only. FastAPI and PostgreSQL have no host port bindings. |
| Public root | `infra/certs/lineup-p207-root.cer` is the DER copy of `root.crt` from the running Caddy instance. Both local exports are ignored by Git. |
| Public root SHA-256 | `60DD1A609E6B5D84AEB3723D8D593069F6004DC04BECCBF4436BDD2BF241D9C5` |
| Host TLS positive | Python 3.12 trusted only the exported root, validated the LAN IP, and received HTTP 200 with exactly `{"status":"ok"}`. |
| Host TLS negative | A fresh Python TLS context without that root reached the same listener and rejected the issuer. |
| Metro LAN | The Windows LAN listener served the iOS development bundle. The bundle contains the prepared origin in Expo's public environment configuration. |
| Regression checks | Mobile typecheck and all five focused tests passed. All 28 backend tests passed against an isolated PostgreSQL 18.7 instance with warnings treated as errors. |

The root and mobile environment files are local and ignored. Keep this stack running and retain its Caddy volume throughout the device comparison. If the LAN address or CA changes, repeat host preparation before collecting device evidence. The [local HTTPS guide](LOCAL_HTTPS.md) covers export, host verification and persistent storage.

## Controlled iPhone check

1. Connect the iPhone and Windows host to the same Wi-Fi. Start Metro from `mobile/` with `node node_modules/expo/bin/cli start --go --lan` using Node 22.23.5. The ignored mobile `.env` must select the prepared HTTPS origin. If Expo Go asks for authentication, sign in with the same Expo account on the phone and in Expo CLI. Scan the Metro QR code and open LineUp. Grant Expo Go local-network access if prompted.
2. With the P2.07 root absent or its full trust switched off, open **Backend health** and tap **Check backend**. Record the result in Expo Go while Metro stays reachable.
3. Transfer only the exported public `.cer` to the phone using a private method you control. On Windows, use `Get-FileHash infra/certs/lineup-p207-root.cer -Algorithm SHA256` to confirm the fingerprint. Compare it with the SHA-256 of the transferred file before installation. If available, use an on-device Shortcut with **Select File → Generate Hash (SHA-256) → Show Result**. Select the saved `.cer` in Files. If the phone cannot hash the file, copy the received file back from the phone as a separate file using a transfer you control and hash that copy on Windows.
4. Open the verified certificate. In Settings, choose **Profile Downloaded** or the profile under **General → VPN & Device Management**, then tap **Install**. Under **General → About → Certificate Trust Settings**, enable full trust for this root. Close Expo Go by swiping its preview away in the App Switcher, reopen the same LineUp project, and check Backend health. Expected success is **Backend is responding.**
5. Disable full trust for that root, close and reopen Expo Go again, then repeat the same probe. Record the rejection. Re-enable full trust, close and reopen Expo Go again, and record successful recovery. Keep the stack, origin and Wi-Fi unchanged.

A generic network error is meaningful here when the controlled trust comparison also shows success with trust enabled. Safari, host CLI requests and Metro launch provide separate checks. They do not establish HTTPS behavior from Expo Go. Full trust applies to certificates issued by the root beyond LineUp. After development, turn it off under **Certificate Trust Settings** and remove the LineUp certificate profile under **VPN & Device Management**. [Expo Go device setup](https://docs.expo.dev/get-started/start-developing/#open-the-app-on-your-device) · [Apple certificate trust](https://support.apple.com/en-ie/102390) · [Apple profile removal](https://support.apple.com/en-gb/guide/personal-safety/ips327569a75/web)

## Expo Go evidence

On 4 December 2026, the operator ran the LineUp health probe in Expo Go 58.0.5 on a physical iPhone 17 with iOS 27.2. The project used Expo SDK 58 (`expo` 58.1.1) from the Windows host, with Docker Desktop serving `https://192.168.0.205:8443`.

| Test | Time reported | Trust state | Expo Go result |
|---|---|---|---|
| A | 01:10 | Before enabling full trust | Unable to reach the backend over HTTPS. |
| B | 01:21 | Full trust enabled | Backend is responding. |
| C | 01:23 | Full trust disabled again | Unable to reach the backend over HTTPS. |
| D | 01:24 | Full trust restored | Backend is responding. |

The operator confirmed the four outcomes and captured one screenshot per test. The screenshot files have not been supplied to the repository. The operator fully closed Expo Go from the App Switcher and reopened LineUp before tests B, C and D. The fail–pass–fail–pass sequence supports certificate trust rejection and recovery in Expo Go at the same origin.

The public root fingerprint was verified on Windows against the running Caddy instance. After certificate installation, the operator confirmed that the received certificate's SHA-256 exactly matched the exported public root: `60DD1A609E6B5D84AEB3723D8D593069F6004DC04BECCBF4436BDD2BF241D9C5`.

This run covers the physical iPhone health probe. Android physical-device execution, live redirect behavior and device-side certificate hostname mismatch were outside this run. Authentication-specific HTTPS verification remains scheduled for P3.04.

## P3.04 iPhone authentication verification

### Host evidence

On 8 December 2026, the isolated Compose project `lineup-p304-device` used its own PostgreSQL and Caddy volumes and served `https://192.168.0.205:8444` on the Windows Wi-Fi address. The existing development database and CA were left untouched. With only the isolated public CA trusted, the host verified the LAN certificate identity and received health `200`, registration `201`, login `200` and current account `200`. The host also rejected the issuer without the isolated CA. This verifies the host path only.

The frozen mobile install, Expo dependency check, TypeScript check, 38 automated mobile tests and both native bundle exports passed. The audit still reports the three previously documented moderate findings. The backend regression suite passed all 175 tests, including 103 disposable PostgreSQL cases, with warnings treated as errors and zero skips.

The isolated public certificate was exported as `.toolchain/p304-device-root.cer` with DER SHA-256 `86B75227F3B7EAFE5A36A84830E135BB36C9A3FDAED2DD37F68236BC8410C08D`. The operator confirmed an exact match on Windows and independently calculated the same fingerprint on the iPhone before installation. The isolated root was then installed and trusted. The original development CA stayed installed and trusted throughout the device verification. Future runs require a fresh isolated environment, their own generated signing key and a new fingerprint comparison. [Local HTTPS guide](LOCAL_HTTPS.md#export-the-public-ca-and-verify-from-windows) · [Signing-key setup](DATA_ACCESS_SETUP.md#configure-and-test-authentication)

### Operator preparation

These are the preparation steps used for the recorded run. For a new run, substitute the rebuilt isolated project's paths, public certificate and origin.

1. Connect the iPhone to the same Wi-Fi and confirm the Windows host still uses `192.168.0.205`. From the repository root, confirm the public DER file's SHA-256 with `Get-FileHash .toolchain/p304-device-root.cer -Algorithm SHA256`. Transfer only this public file, compare the received fingerprint before installation and enable full trust for this isolated root. Record whether it was trusted before the check. [Fingerprint and trust procedure](#controlled-iphone-check)
2. From the repository root in an interactive PowerShell terminal, run the following command and choose disposable manager passwords at the hidden prompts. Keep them locally for this check.

   ```powershell
   $lineupDevice = @('compose','-p','lineup-p304-device','--env-file','.toolchain/p304-device.env','-f','compose.yaml','-f','.toolchain/p304-device.compose.yaml')
   docker @lineupDevice exec api python -m app.provision_demo
   ```

3. Open the isolated Metro project at `exp://192.168.0.205:8082` in Expo Go and grant Local Network access if prompted. If Metro is stopped, start it from `mobile/` with Node.js 22.23.5 and the following settings. Scan the Metro QR code or open the listed Expo URL. **Backend health → Check backend** should show **Backend is responding.**

   ```powershell
   $env:EXPO_NO_DOTENV = '1'
   $env:EXPO_PUBLIC_API_BASE_URL = 'https://192.168.0.205:8444'
   $env:REACT_NATIVE_PACKAGER_HOSTNAME = '192.168.0.205'
   node node_modules/expo/bin/cli start --go --lan --port 8082
   ```

### Device scenarios

| Case | Action and expected observation |
|---|---|
| A | Open **Create a player account**. Use a fresh fictional `@example.test` email and a locally chosen 15–128 character password. Confirm the app returns to Sign in with **Account created.** |
| B–C | Sign in as that player. Check **Discover** and **Account**, including the Player label. The manager's Venue tab should be absent. |
| D | Swipe Expo Go away in the App Switcher, then reopen the same project. Confirm the player shell returns after the session check. |
| E | Sign out via **Account**, fully close Expo Go again and reopen. Confirm it stays on Sign in. |
| F–G | Sign in as `manager.harbor@example.test` using the provisioned password. Check **Venue** and the Venue manager label under **Account**. The player’s Discover tab should be absent. |
| H | Sign out and submit a deliberately incorrect disposable password. Expect **Email or password is incorrect.** |
| I | Sign in with a disposable account, then use the isolated signing-key rotation below. Background and foreground the app. Expect the session-ended message and Sign in. Reopen the app once to confirm the rejected token was removed. |
| J | Sign in again. Stop only the isolated proxy with `docker @lineupDevice stop caddy`. Background and foreground Expo Go. Expect a retryable session check with no role shell. Run `docker @lineupDevice start caddy`, then tap **Retry session check**. Expect the original role shell to return. |
| K | With full trust enabled, confirm successful registration or login over the isolated HTTPS origin. If practical, sign out, turn off full trust **only for the isolated root**, fully close and reopen Expo Go, and try a disposable login. Expect an HTTPS connection error. Re-enable trust and repeat to confirm recovery. Restore the trust setting to its prior state when finished. |

For case I, rotate the key only on the prepared demo API. This invalidates an issued test token while preserving the database, Caddy and CA. The original process environment is restored when the command ends. The isolated API retains its rotated key until the next container recreation.

```powershell
$lineupPriorKey = $env:JWT_SIGNING_SECRET
try {
    $env:JWT_SIGNING_SECRET = py -3.12 -c "import secrets; print(secrets.token_hex(32))"
    if ($LASTEXITCODE -ne 0) { throw 'Signing-key generation failed' }
    docker @lineupDevice up -d --wait --no-deps --force-recreate api
    if ($LASTEXITCODE -ne 0) { throw 'Isolated API restart failed' }
} finally {
    if ($null -eq $lineupPriorKey) {
        Remove-Item Env:JWT_SIGNING_SECRET -ErrorAction SilentlyContinue
    } else {
        $env:JWT_SIGNING_SECRET = $lineupPriorKey
    }
}
```

### P3.04 device evidence

The operator reconfirmed an **iPhone 17** running **iOS 27.2** and **Expo Go 58.0.5**. The app used Expo SDK 58 and SecureStore 58.0.3 on `feat/p3-04-mobile-session`, based on `693a8aa8be92f3614838ae36b5b53c2eedfdf389`. The operator tested from **10:50 to 11:09 CET on 8 December 2026** using `exp://192.168.0.205:8082` and the isolated HTTPS origin above. The provisioning command created two managers. The operator supplied their disposable passwords at hidden prompts.

| Case | Time (CET) | Operator-confirmed result |
|---|---|---|
| Preparation | 10:50 | **Pass.** Backend health showed “Backend is responding.” |
| A | 10:51 | **Pass.** Registration returned to Sign in with “Account created. Sign in to continue.” The password was cleared, and no signed-in navigation or automatic login followed. The operator registered the intended disposable address after an initial typo. |
| B | 10:56 | **Pass.** The player signed in and opened Discover. |
| C | 10:56 | **Pass.** The player saw Discover, Account and Backend health. Account showed the correct email and Player role. Venue was absent. |
| D | 10:57 | **Pass.** The operator fully closed Expo Go in the App Switcher and reopened the same project. The saved player session was restored. |
| E | 10:58 | **Pass.** After signing out and fully restarting Expo Go, Sign in opened with empty fields. Discover and Account remained unavailable. |
| F | 10:59 | **Pass.** The provisioned Harbor manager signed in and opened Venue. |
| G | 10:59 | **Pass.** The manager saw Venue, Account and Backend health. Account showed the correct email and Venue manager role. Discover was absent. |
| H | 11:00 | **Pass.** A wrong password displayed “Email or password is incorrect.” The password was cleared and protected navigation stayed closed. |
| I | 11:02 | **Pass.** Rotation of the disposable API signing key invalidated the active token. The app displayed “Your session has ended. Sign in again.” Reopening Expo Go stayed at Sign in. |
| J | 11:06–11:07 | **Pass.** Airplane mode with Wi-Fi off caused the HTTPS connection error. The app showed “Retry session check” and “Remove saved session” with role navigation hidden. After connectivity returned, the operator tapped Retry session check and Venue returned without re-entering credentials. |
| K | 11:09 | **Pass.** Registration and authentication succeeded with trust enabled. The operator signed out, fully closed Expo Go and disabled trust for only the isolated root. Valid credentials then produced an HTTPS connection error. The operator fully closed Expo Go again, restored trust for the isolated root, reopened the project and successfully signed in to Venue. The original root stayed trusted. |

Screenshots were reviewed in the operator's conversation. This record uses the operator's observations. The device run supports FR-01, FR-03, FR-04, NFR-04, NFR-10, NFR-11, UC-02, UC-03 and ADR-001 within the authentication scope. It establishes physical iOS authentication over validated HTTPS and restart behavior in Expo Go. Case I exercised controlled invalidation. Natural 60-minute expiry, physical Android, live redirects, native backup and reinstall behavior, production builds and formal NFR-03 usability remain unverified. Local logout leaves a copied token valid until expiry under the approved contract. NFR-09 and NFR-11 remain broader than these cases. Activity discovery and venue management remain placeholders.

### Post-verification cleanup

The host cleanup removed the isolated Compose containers, networks, database and CA volumes, local API image, temporary environment and override files, CA exports and verification bundles. The dedicated Metro process was stopped, and the 8082 and 8444 listeners were confirmed closed. The checkpoint used process-scoped mobile configuration. The original environment files and public CA exports were preserved.

After cleanup, the original containers were started briefly. PostgreSQL and FastAPI reached healthy status, and a strict HTTPS request to `https://192.168.0.205:8443/health` returned HTTP 200 with the exact liveness payload using the original P2.07 public CA. The original container identities, volume names and creation times, CA fingerprint and environment files were verified. The containers were returned to their prior stopped state.

The operator confirmed removal of the temporary P3.04 certificate profile from the iPhone. Metro was then temporarily restarted so the operator could reopen the same LineUp project at `exp://192.168.0.205:8082`. The isolated HTTPS backend stayed offline. When the session check failed, the operator tapped **Remove saved session**. At **11:25 CET on 8 December 2026**, **Sign in** appeared with empty credential fields and no authenticated navigation. The operator then closed Expo Go.

The temporary Metro process was stopped after operator confirmation. Ports 8082 and 8444 were confirmed closed. The isolated backend, database, CA and temporary configuration remained removed. The original development containers remained stopped, with their volumes, CA fingerprint and HTTPS binding intact.

## P4.03 iPhone publication checkpoint

Prepared on 8 December 2026 on `feat/p4-03-mobile-publication` from `9045e2e`. The isolated Compose project `lineup-p403-device` used its own PostgreSQL database and Caddy CA volumes. It served HTTPS at `https://192.168.0.205:8445` and Metro at `exp://192.168.0.205:8083`. The host verified the LAN certificate identity and exact `/health` response with the isolated CA and observed certificate rejection with default trust. The automated checks and completed iPhone observations are recorded separately below. Physical Android execution remains unverified.

At the initial checkpoint, automated verification passed 397 backend tests, including 218 PostgreSQL cases, and 57 mobile tests, including the 38 existing cases. Both suites completed with zero skips. The frozen mobile install, TypeScript and Expo dependency compatibility checks passed. The pinned dependency audit reported the three previously documented moderate findings. [Foundation checks](CI_CHECKS.md#reproduce-the-mobile-job)

### P4.03 operator preparation

1. Connect the iPhone to the host's Wi-Fi. Transfer only `.toolchain/p403-device-root.cer`. Compute SHA-256 over the received DER file and confirm it is exactly `B7124C1E013483821CEDAEF660C6942168F9042E2BC56A65FC82E573F52E7FBC` **before installation**. You can compare the returned file's hash with `Get-FileHash -Algorithm SHA256 <received-file>` if needed. Install that public certificate and enable full trust in **Settings → General → About → Certificate Trust Settings**. Leave the existing development CA unchanged. [Certificate comparison and trust procedure](#controlled-iphone-check)
2. From the repository root in an interactive PowerShell terminal, provision the two managers. Choose disposable manager passwords only at the hidden prompts and keep them local.

   ```powershell
   $lineupDevice = @('compose','-p','lineup-p403-device','--env-file','.toolchain/p403-device.env','-f','compose.yaml','-f','.toolchain/p403-device.compose.yaml')
   docker @lineupDevice exec api python -m app.provision_demo
   ```

3. Open `exp://192.168.0.205:8083` in Expo Go and grant Local Network access if prompted. Use **Backend health → Check backend** and record **Backend is responding.** All API checks below use the trusted HTTPS origin. Record device model, iOS version, Expo Go version, Expo SDK, origin, fingerprint comparison, local time, and exact observed messages. Keep passwords and tokens out of screenshots and notes.

### P4.03 device checklist

| Case | Action and expected observation |
|---|---|
| A | Sign in as `manager.harbor@example.test`. **Venue** should show Harbor Sports Hall and its location. Tap **Publish activity**. Verify that only Hall A is offered and the manager still has **Account** and **Backend health**. |
| B | Select Hall A and enter `badminton`, start **2026-12-12 18:00**, end **19:00** that day, limits **4** and **8**, price **50.00**, enrollment deadline **16:00**, and cancellation deadline **15:00**. Use these dates only while they are future and move all four timestamps together if needed. Tap **Review activity** and verify all values and the Copenhagen offset. Tap **Publish now** once. Expect **Activity published**, **Pending confirmation**, **Enrollment available**, and **50.00 DKK**. Record the activity ID and verify the row with the command below. |
| C | Return to Venue and submit another activity for Hall A on the same date from **18:30** to **19:30**, with the same deadlines. Expect **This court already has an activity in that time slot.** Verify that the entered values are still present and that the database has no second row for the conflicting slot. |
| D | Change the second start to **19:00** and end to **20:00**. Review and publish. Expect a second successful confirmation and verify the adjacent row. |
| E | On a fresh form, try minimum **9** and maximum **8**, an end equal to the start, an enrollment deadline after the start, and price **12.345**. Tap **Review activity** and record the English validation messages. Check the cancellation deadline independently with a valid enrollment deadline. For the Expo runtime timezone check, preview **2026-10-25 02:30** and verify that the two occurrence choices show **UTC+02:00** and **UTC+01:00**. Preview **2026-03-29 02:30** and verify that the local time is rejected. Exit the form without publishing the DST examples. |
| F | Sign out, then sign in as `manager.meadow@example.test`. Verify that Venue is Meadow Sports Ground and the picker offers only its own field. Sign out, register a fresh disposable `@example.test` player and sign in. Verify **Discover**, **Account**, and **Backend health**, with Venue and publication controls absent. |
| G | Background and foreground the app while signed in. Verify the current role after session revalidation. Sign out under Account, fully close Expo Go and reopen the same project. Verify that Sign in returns and no venue or account information is visible. |

Run the following on the host after B, C and D to verify the committed rows in the disposable database. Compare the ID from the app and confirm `pending`, `5000` minor units and the expected UTC instants. The command displays schedule data and contains no credentials.

```powershell
docker @lineupDevice exec -T db psql -U lineup_p403 -d lineup_p403 -v ON_ERROR_STOP=1 -c 'SELECT a.id, v.name AS venue, c.label AS court, a.sport, a.starts_at, a.ends_at, a.enrollment_deadline_at, a.cancellation_deadline_at, a.minimum_participants, a.maximum_participants, a.price_minor, a.confirmation_state FROM activities AS a JOIN courts AS c ON c.id = a.court_id JOIN venues AS v ON v.id = c.venue_id ORDER BY a.starts_at, a.id;'
```

Record observed outcomes separately from this checklist. Keep the isolated environment running until operator confirmation, then clean up only the resources created for this checkpoint. The operator controls removal of the temporary certificate profile on the phone.

### P4.03 physical iPhone observations

On 8–9 December 2026, the operator used an iPhone 17 with iOS 27.2 and Expo Go 58.0.5 running Expo SDK 58. The operator independently matched the DER SHA-256 on Windows and the iPhone to `B7124C1E013483821CEDAEF660C6942168F9042E2BC56A65FC82E573F52E7FBC`. Expo Go loaded `exp://192.168.0.205:8083`, connected over `https://192.168.0.205:8445`, and displayed “Backend is responding.” The Harbor manager saw Harbor Sports Hall and Hall A. The Meadow manager saw Meadow Sports Ground and Pitch 1, with Harbor's court absent. A registered player accessed Discover with Venue and publication controls absent.

The operator published two badminton activities scheduled for 10 December 2026 at Harbor Sports Hall, Hall A, with minimum 4, maximum 8, price 50.00 DKK, enrollment deadline 16:00 and cancellation deadline 15:00 Copenhagen time. PostgreSQL verified both rows on the same court, `fcd789e8-c909-5f17-85e2-585049ac5ee8`, with UTC deadlines 15:00 and 14:00, the entered limits and `price_minor = 5000`.

| Activity ID | Copenhagen time | UTC time | State |
|---|---|---|---|
| `eee33625-8ba5-416e-a85a-d1f55e6c4c2d` | 18:00–19:00 | 17:00–18:00 | pending |
| `5f691c51-1790-40c1-9c07-d5ab66e0ce83` | 19:00–20:00 | 18:00–19:00 | pending |

The overlapping 18:30–19:30 request displayed “This court already has an activity in that time slot.” The submitted values remained, and PostgreSQL had no additional row for that slot. The adjacent 19:00–20:00 submission displayed “Activity published” and “Pending confirmation · Enrollment available.” Its returned ID matched the database row above.

| Invalid input or preview | Operator-observed result |
|---|---|
| Minimum 9, maximum 8 | “Maximum must be at least the minimum.” |
| Equal start and end | “End must be after the start.” |
| Enrollment deadline after start | “Deadline must be at or before the start.” |
| Cancellation deadline after start | “Deadline must be at or before the start.” |
| Price 50.001 DKK | “Enter a nonnegative DKK amount with up to two decimals, within the supported range.” |
| 28 March 2027 at 02:30 | “This local time does not exist in Copenhagen.” |
| 31 October 2027 at 02:30 | The operator selected and reviewed both occurrences. The first occurrence at UTC+02:00 was operator-confirmed. One screenshot shows the second occurrence at UTC+01:00 and the earlier deadlines at UTC+02:00. Both were previewed without publication. |

After about ten seconds in the background, Expo Go resumed the authenticated player session. Signing out, fully closing Expo Go, and reopening the project returned to Sign in. Windows restarted between sessions. The existing disposable project was restarted with the same database and CA, and the host rechecked the two preserved activity rows and CA fingerprint.

The operator reproduced two failures while signed in as a manager. Taking a screenshot closed the open publication form, and backgrounding then returning to Expo Go opened Venue instead of the form. Authentication survived both. The code review confirmed the foreground reset path. The current-account check transitions the application to `restoring`, which unmounted `ManagerVenue` and discarded its component-local editor. The correction retains the editor in memory while checking current authority, and restores it only after the account, venue and relevant court are verified again. Meadow's static badminton placeholder was replaced with a descriptive example from its current venue.

### P4.03 physical lifecycle retest

On 9 December the Harbor manager entered a draft for 15 December 2026 from 18:00 to 19:00 Copenhagen time, with a price of 75.50 DKK and invalid limits of 9 and 8. The open form retained its values and validation message through the screenshot and foreground checks. After the operator corrected the limits to 4–8, Review activity survived backgrounding and foregrounding with all values intact. Foreground revalidation reset the form's scroll position to the top. This is a non-blocking usability limitation.

Signing out and back in as Harbor opened a fresh form. Signing in as Meadow showed Meadow Sports Ground, Pitch 1 and the `football` suggestion, with Harbor's draft absent. The operator submitted no retest activity.

Before cleanup, an independent read-only PostgreSQL query returned exactly the two recorded activities. Both remained `pending`, with the same IDs, court, sport, UTC times and deadlines, limits 4–8 and price of 5000 minor units. The host public CA fingerprint also matched the original isolated certificate.

This verifies the iPhone publication flow and its scope for FR-04, FR-09–FR-11, FR-47–FR-49, NFR-10–NFR-11, UC-05 and ADR-001. Periodic expiry, its enrollment and payment effects, and physical Android execution remain outside the observed results.

### P4.03 final automated verification

Final verification passed 397 backend tests, including 218 PostgreSQL cases, with warnings treated as errors, and all 61 mobile tests, including the 38 existing cases. Both suites had zero skips. The frozen mobile install, TypeScript, Expo dependency compatibility, and iOS and Android Metro exports passed. The backend, migration history and mobile dependency manifests matched the P4.02 base. [Foundation checks](CI_CHECKS.md#reproduce-the-mobile-job)

### P4.03 host cleanup

After the final read-only database check, the host stopped the dedicated Metro process and removed the `lineup-p403-device` containers, networks, database and CA volumes, local API image, and temporary configuration and CA exports. Ports 8083 and 8445 were confirmed closed. The original development containers, volumes, networks, configuration and CA were verified unchanged. Removal of the temporary CA profile from the iPhone has not been confirmed.
## P5.03 iPhone discovery checkpoint

This checkpoint used `feat/p5-03-mobile-discovery` based on `95127eef5cbd30e6d1d5a311beaffa63d0a39826`. The disposable Compose project `lineup-p503-device` served `https://192.168.0.205:8446` with its own PostgreSQL and Caddy CA volumes. Its schema reached `0003_availability_data`. The host verified the HTTPS certificate and exact `GET /health` response, and observed certificate rejection without trust in the isolated root. Before provisioning, PostgreSQL contained zero users, activities, enrollments, and payment methods. The host verified the iOS Expo manifest and live discovery bundle for the separate Metro process at `exp://192.168.0.205:8084`.

### P5.03 operator setup

1. Connect the iPhone to the host's Wi-Fi. From the repository root, hash the isolated public certificate.

   ```powershell
   Get-FileHash -Algorithm SHA256 -LiteralPath .toolchain/p503-device/root.cer
   ```

   The expected DER SHA-256 is `B80C7AB08B7187D9F7880719E9B2C593ABAAA31BF992BC7D96A2312AC49B09B0`. Transfer only `root.cer` privately. Compare the SHA-256 of the received file using a trusted SHA-256 utility or by returning that file privately to the host and hashing it there. Install the matching certificate profile and enable full trust under **Settings → General → About → Certificate Trust Settings**. [Certificate comparison and trust procedure](#controlled-iphone-check)

2. Open `exp://192.168.0.205:8084` in Expo Go and allow Local Network access. Open **Backend health** and select **Check backend**. Expect **Backend is responding.** Discovery and authentication use the checkpoint's HTTPS API origin.
3. Register a disposable Player such as `p503.player@example.test` in the app, then sign in and check the empty Discover list. Keep the password local. After checking the empty list, sign out and provision the managers from the repository root. Choose the two disposable passwords at the hidden prompts.

   ```powershell
   $p503 = @('compose','-p','lineup-p503-device','--env-file','.toolchain/p503-device/device.env','-f','compose.yaml','-f','.toolchain/p503-device/ports.compose.yaml')
   docker @p503 exec api python -m app.provision_demo
   $p503Date = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::Now, 'Romance Standard Time').Date.AddDays(2).ToString('yyyy-MM-dd')
   $p503Date
   ```

   Use the printed future Copenhagen date for all four timestamps in each activity. The manager sign-in accounts are `manager.harbor@example.test` and `manager.meadow@example.test`.

### P5.03 device checklist

| Step | Action and expected observation |
|---|---|
| 1 | Verify trusted HTTPS in **Backend health**, then register and sign in as the disposable Player. **Discover** should show **No activities are currently available**. |
| 2 | Sign out and sign in as Harbor manager. Publish `badminton` on Hall A, 18:00–19:00, minimum 4, maximum 8, price 50.50 DKK, enrollment deadline 16:00, cancellation deadline 15:00. Record the Activity ID from the receipt. Then publish `football` on the same court from 19:00–20:00 using the same deadlines and capacity and a price of 0 DKK. |
| 3 | Sign in as the Player. **All sports** shows both activities in start order. Apply `badminton`, then `football`, and verify matching cards. Apply `table-tennis` and verify the unmatched message. Apply `Badminton` and verify English validation. Clear with **All sports**. |
| 4 | Open a card and compare sport, venue, location, court, start and end, both deadlines, limits, count, remaining capacity, price, Pending confirmation, and Available enrollment against the receipt and database query. The two activities show 0 of 8 places held. The time display includes the Copenhagen UTC offset. **Join activity** is disabled. |
| 5 | Apply `badminton` and leave its card visible. Run the controlled deadline update below. Tap the card before refreshing the list. Its detail remains inspectable with **Pending** confirmation, **Closed** enrollment, and a disabled **Join activity** action. **Back to Discover** refreshes badminton and shows the unmatched message. **All sports** still shows football. |
| 6 | Open football. Background and foreground the app, then verify the same details refresh after the session check. Switch tabs and return to **Discover**, and use **Refresh details** and **Refresh activities**. **Back to Discover** keeps the selected sport filter. Sign out from **Account**, then sign in again and verify a fresh Discover list. |
| 7 | Sign out and return as a manager. Verify **Venue**, select an authorized court, and publish an adjacent activity starting at 20:00 with the same future date and valid deadlines. Recheck the disposable database. Enrollment and payment method counts should remain zero. |

Use the following read-only query before and after the stale-result exercise. Activity timestamps are recorded in UTC by the database session. Compare them with the app's Copenhagen time and explicit offset.

```powershell
docker @p503 exec -T db psql -U lineup_p503 -d lineup_p503 -v ON_ERROR_STOP=1 -c 'SELECT a.id, v.name AS venue, v.location, c.label AS court, a.sport, a.starts_at, a.ends_at, a.enrollment_deadline_at, a.cancellation_deadline_at, a.minimum_participants, a.maximum_participants, a.price_minor, a.confirmation_state FROM activities a JOIN courts c ON c.id = a.court_id JOIN venues v ON v.id = c.venue_id ORDER BY a.starts_at, a.id;'
docker @p503 exec -T db psql -U lineup_p503 -d lineup_p503 -v ON_ERROR_STOP=1 -c 'SELECT (SELECT count(*) FROM enrollments) AS enrollments, (SELECT count(*) FROM payment_methods) AS payment_methods;'
```

Use this controlled update only after the badminton card is visible. Enter the exact badminton UUID from the publication receipt. The database guard and row filter restrict the adjustment to one future Pending badminton activity at this checkpoint. Check that the update returns exactly that one row before tapping the cached card.

```powershell
$p503Activity = [guid]::ParseExact((Read-Host 'Badminton Activity ID'), 'D').ToString()
@'
BEGIN;
DO $guard$
BEGIN
    IF current_database() <> 'lineup_p503' THEN
        RAISE EXCEPTION 'Use the P5.03 disposable database';
    END IF;
END
$guard$;
UPDATE activities
SET enrollment_deadline_at = statement_timestamp()
WHERE id = :'activity_id'::uuid AND sport = 'badminton' AND confirmation_state = 'pending'
  AND starts_at > statement_timestamp() AND enrollment_deadline_at > statement_timestamp()
RETURNING id, confirmation_state, enrollment_deadline_at;
COMMIT;
'@ | docker @p503 exec -T db psql -U lineup_p503 -d lineup_p503 -v ON_ERROR_STOP=1 -v "activity_id=$p503Activity" -f -
```

Record the device model, iOS and Expo Go versions, local test time, certificate fingerprint comparison, observed screen messages, and the activity IDs and counts. Keep passwords and tokens out of screenshots and notes. Physical Android execution and enrollment or payment acceptance are outside this checkpoint.

During the checkpoint, `docker @p503 up --wait` could restore the isolated project, and the following command could restart Metro from its disposable copy. The process ID was recorded in `.toolchain/p503-device/metro.pid`.

```powershell
$p503Node = (Resolve-Path .toolchain/node-22.23.5/node.exe).Path
$p503Mobile = Join-Path ([System.IO.Path]::GetTempPath()) 'lineup-p503-device-mobile'
$env:EXPO_PUBLIC_API_BASE_URL = 'https://192.168.0.205:8446'
$env:REACT_NATIVE_PACKAGER_HOSTNAME = '192.168.0.205'
$env:EXPO_HOME = Join-Path $p503Mobile '.expo-home'
$env:EXPO_NO_DOTENV = '1'
$env:EXPO_NO_TELEMETRY = '1'
Push-Location -LiteralPath $p503Mobile
try { & $p503Node node_modules/expo/bin/cli start --go --lan --port 8084 --max-workers 2 }
finally { Pop-Location }
```

### P5.03 operator observations on 11 December 2026

The operator confirmed the documented DER SHA-256 before installing the public certificate, opened the project in Expo Go, and saw **Backend is responding.** The disposable Player registered, signed in, and saw **No activities are currently available** before publication. Harbor and Meadow managers then published the following activities for 15 December 2026. All displayed times used Copenhagen time (UTC+01:00).

| Activity and ID | Venue and court | Schedule | Original enrollment and cancellation deadlines | Minimum / maximum | Price |
|---|---|---|---|---|---|
| Badminton `c8d29da6-2ac4-4d33-b6f2-e921585796da` | Harbor Sports Hall, Hall A | 18:00–19:00 | 16:00 / 15:00 | 4 / 8 | 50.00 DKK |
| Football `e5b0c944-00ff-4cc7-bce2-7676d483f661` | Meadow Sports Ground, Pitch 1 | 20:00–21:30 | 18:00 / 17:00 | 10 / 14 | 75.50 DKK |

The operator confirmed badminton publication. Its receipt was unavailable for review, and its persisted schedule and discovery details provided the evidence. Discover showed badminton followed by football. Each sport filter returned its matching activity, `tennis` displayed **No available activities match this sport**, and **All sports** restored both. Details matched the persisted schedules, prices and participant limits. Both showed zero held places and a disabled **Join activity**. Refresh produced no duplicates. Foreground revalidation preserved the selected screen. After sign-out, the manager could access **Venue** and **Publish activity** with the Player discovery state cleared.

The operator deliberately expired badminton's enrollment deadline in the disposable database. An already-open detail screen subsequently showed **Pending** confirmation, **Closed** enrollment, and **The enrollment deadline has passed.** The count, capacity, price and disabled Join control were preserved. Returning to Discover showed football alone. Direct navigation from a stale list card was covered by automated state tests. The physical observation covered the refresh of an already-open detail screen.

The final read-only database check found both activities Pending. The badminton enrollment deadline was `2026-12-11 11:19:28.670558+00` after the intentional update, and the football deadline was `2026-12-15 17:00:00+00`. The database contained one Player, two Venue Managers, zero enrollments, and zero payment methods. Periodic cancellation, enrollment and payment acceptance, and physical Android testing remain outside this evidence. Removal of the temporary certificate profile from the phone is unconfirmed.

After the database check, the checkpoint Metro process, Compose project, isolated volumes, and temporary files were removed. The original development container IDs and states, volume names, and environment file hashes matched before and after cleanup.

## P6.03 iPhone payment methods checkpoint

The isolated Compose project was `lineup-p603-device`. The app used `exp://192.168.0.205:8085` and the HTTPS API origin `https://192.168.0.205:8447`. The public certificate was exported to `.toolchain/p603-device/root.cer` with DER SHA-256 `2BDB4BCDF4D82F9FCB7C65FB855EE6ED2D0FC8F4D34C48AC6EE64F1F9CAA118D`. Separately from the device observations, the host verified certificate rejection without trust and verified that dropping a committed POST response left exactly one method retrievable by GET. The automated mobile test verified the GET, POST, GET request sequence and the separate deliberate POST.

### Operator procedure used for this checkpoint

1. Connect the iPhone to the host Wi-Fi. Hash the public file with `Get-FileHash -Algorithm SHA256 -LiteralPath .toolchain/p603-device/root.cer`. Transfer only that file privately, verify the received file against the fingerprint above, install the profile, then enable full trust under **Settings → General → About → Certificate Trust Settings**. [Certificate comparison and trust procedure](#controlled-iphone-check)
2. Open `exp://192.168.0.205:8085` in Expo Go and grant Local Network access. Tap **Backend health → Check backend** and confirm **Backend is responding**.
3. Register and sign in as a disposable Player such as `p603.player@example.test`. Keep the password local. Open **Account → Payment methods**, check the empty state, register one simulated method, select it, and refresh. Verify the selection stays on the same row. Background and foreground the app and check that the selection returns after session and list refresh.
4. On the host, activate the response-drop configuration using the commands below. Keep the methods screen open. Tap **Register simulated method** once. Check that the app refreshes the list, that exactly one new method appears, and that the app asks you to check the list before deliberately registering again. Select the recovered method. Restore the normal proxy configuration before continuing.
5. To check a failed recovery, start on the loaded methods screen, stop only the isolated Caddy service with `docker @p603 stop caddy`, and tap **Register simulated method**. Verify that the unknown-outcome message appears, refresh fails, and registration stays disabled. Restart Caddy with `docker @p603 start caddy` and tap **Refresh methods**. Verify registration becomes available after the GET succeeds. For this disconnected attempt the list should have the same count. Use a separate deliberate tap to register again.
6. Sign out. Register and sign in as a second disposable Player, then verify the list is empty and no method is selected. If checking the Venue Manager shell, provision demo managers on this checkpoint only with `docker @p603 exec api python -m app.provision_demo`, choose passwords at the hidden prompts, then sign in as `manager.harbor@example.test`. Verify **Account** has no Payment methods action.
7. Record the device model, iOS and Expo Go versions, local time, fingerprint comparison, and observed outcomes. Keep passwords and tokens out of screenshots and notes.

```powershell
$p603 = @('compose','-p','lineup-p603-device','--env-file','.toolchain/p603-device/device.env','-f','compose.yaml','-f','.toolchain/p603-device/ports.compose.yaml')
$p603Files = '.toolchain/p603-device'
# Drop only successful registration responses after the API commits.
Copy-Item "$p603Files/drop-response.Caddyfile" "$p603Files/Caddyfile" -Force
docker @p603 up -d --wait --no-deps --force-recreate caddy
```

After observing the recovery, restore normal HTTPS in the same PowerShell session.

```powershell
Copy-Item "$p603Files/normal.Caddyfile" "$p603Files/Caddyfile" -Force
docker @p603 up -d --wait --no-deps --force-recreate caddy
```

### P6.03 physical iPhone observations

The operator completed the checkpoint on 11 December 2026 at approximately 13:35–13:50 Copenhagen time. The operator confirmed the matching certificate fingerprint and successful trusted HTTPS. The iPhone model, iOS version, and installed Expo Go version were unconfirmed for this run.

- `player@example.test` registered and signed in, then opened **Account → Payment methods**. The list was empty, the simulation disclaimer was visible, and the screen asked for no card details. The first registration succeeded. The operator explicitly selected it and observed the row highlight after manual refresh and foreground session revalidation.
- With the response-drop proxy configuration active, one registration tap produced exactly one additional method. The app displayed “Methods refreshed. Check the list for your registration and select a method. If needed, register another explicitly.” The original selection stayed visible and registration became available after recovery. The result is consistent with the separate host and automated GET recovery evidence.
- The operator restored normal proxy configuration, stopped only Caddy, and attempted registration. The app displayed “The registration outcome is unknown. Refresh your methods before registering again.” and “Unable to refresh payment methods. Try refreshing again.” **Refresh methods** remained enabled and **Register simulated method** appeared disabled. After restarting Caddy, the operator refreshed and deliberately registered again. The final screenshot showed three methods, the third selected, registration enabled, and no remaining connection error.
- The second Player, `p603.player2@example.test`, saw an empty list with no inherited selection. After provisioning demo managers in the isolated database, `manager.harbor@example.test` showed the Venue Manager role and Venue navigation. Its Account screen lacked a Payment methods action.

The operator's read-only database query and an independent pre-cleanup check of `lineup_p603` agreed on all three persisted methods. UTC timestamps and UUID prefixes matched the screenshot evidence.

| Method UUID prefix | Registered at (UTC) | Observed action |
|---|---|---|
| `4240bb2b` | `2026-12-11 12:35:21.029366+00` | Normal registration |
| `3703afc6` | `2026-12-11 12:41:36.334636+00` | Registration with lost response |
| `9d55c0ff` | `2026-12-11 12:47:24.519777+00` | Deliberate registration after recovery |

`player@example.test` owned all three methods. The second Player and both demo managers, `manager.harbor@example.test` and `manager.meadow@example.test`, owned zero. The disconnected attempt persisted no extra method. Activities and enrollments both totaled zero. The device evidence covers simulated registration and selection. Physical Android, real-provider compatibility, payment collection, and enrollment acceptance remain outside this checkpoint.

After confirming the database evidence, the host stopped the checkpoint Metro process and removed the Compose project, isolated database and CA volumes, checkpoint image, and temporary files. Ports 8085 and 8447 were closed. The original development container identities and states, volume identities, and local configuration hashes matched before and after cleanup. Removal of the temporary CA profile from the physical iPhone remains unconfirmed.
