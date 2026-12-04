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
