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
