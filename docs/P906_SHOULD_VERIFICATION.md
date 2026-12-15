# P9.06 Should-have fit criteria verification

Evidence collected on 15 December 2026 on the P9.04 merge `adddfac`. P9.06 adds verification assets and leaves product code unchanged. The [approved requirements](REQUIREMENTS.md) govern the verdicts. The [P9.01 mandatory matrix](P901_MUST_VERIFICATION.md) remains the evidence for its original implementation version.

| Requirement | Approved requirement and fit criterion | Verdict |
|---|---|---|
| NFR-02 | The system shall return activity search and filtering results within two seconds under the defined test workload. At least 95% of 100 requests complete within two seconds using a dataset of 100 activities and ten concurrent users. | **Pass** in the measured local prototype environment. |
| NFR-03 | The system shall support efficient activity discovery and enrollment for first-time users. At least four out of five representative first-time users successfully find and enroll in an available activity within three minutes without assistance, using prepared accounts and payment methods. | **Not verified.** Five independent participants were unavailable. |
| NFR-09 | The system shall support core player workflows on Android and iOS. Registration, authentication, payment, activity discovery, filtering, enrollment, and enrollment cancellation pass the same test scenarios on one supported Android version and one supported iOS version. | **Partial.** Historical iPhone and build evidence exists. Current paired runtime verification remains outstanding. |
| NFR-12 | The system shall separate payment-provider integration from activity enrollment and confirmation logic. Replacing one simulated payment provider implementation with another test implementation requires no changes to the enrollment or confirmation business logic, verified through automated integration tests. | **Pass** in the pinned PostgreSQL integration test. |

## NFR-02 discovery performance

The host was Windows NT build 26300 on an Intel Core i7-1355U. Docker Desktop Engine 27.5.1 and Compose 2.32.4 ran Linux x86-64 on WSL2. The benchmark container saw 12 logical CPUs and about 7.6 GiB of memory. It used Python 3.12.16, FastAPI 0.165.1, Uvicorn 0.55.0, HTTPX 0.29.0 and PostgreSQL 18.7 (Debian). The command starts a unique Compose project with the existing test database marker, tmpfs storage, no published ports and an empty environment file. Cleanup removed the test container, network and local image.

The fixture contained exactly 100 activities across five venues, ten courts and five sports, with Copenhagen evening slots over five dates. There were 80 Available Pending activities with 20 held places distributed across 20 of them, ten Closed Confirmed activities and ten Cancelled activities. Ten distinct persisted Player accounts signed in through the real login endpoint and used separate authenticated HTTP connections. Each ran one unmeasured unfiltered discovery warm-up. Ten synchronized rounds then issued one measured request per user per round. Unfiltered, sport-only, location-only, date-only and combined requests each occurred 20 times.

Timing used a monotonic clock around HTTP GET through receipt of the full response body. Uvicorn served the normal `GET /api/v1/activities` route over real TCP loopback HTTP. This includes bearer authorization, database work, and response delivery. Login, startup and warm-up were outside the measurement. HTTPS and the LAN path were outside this isolated benchmark. Every measured response was retained and checked against the expected ordered IDs. Errors would count in the denominator and could not qualify as successful requests within the threshold. The p95 is the nearest-rank observation.

| Measured | Successful | Unsuccessful | Minimum | Median | p95 | Maximum | Within 2 seconds |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 100 | 0 | 38.96 ms | 81.03 ms | 96.67 ms | 104.43 ms | **100 of 100 (100%)** |

The observed 100% meets the approved 95% threshold for UC-04 in this environment. This workload used ten local connections, a fixed small dataset and warm caches. The result supports local prototype performance for this workload. Production traffic, network latency and deployment capacity require separate measurements. [Raw observations](verification/p906-performance-results.json) · [Benchmark implementation](verification/p906-performance.py)

The approved NFR-02 workload specifies request count, dataset size, concurrent users and latency. It does not specify HTTPS or LAN transport. Loopback HTTP therefore satisfies the timing boundary for this criterion. It supplies no evidence for the separate HTTPS requirements.

From the repository root in Git Bash:

```bash
bash docs/verification/p906-performance.sh > .toolchain/p906-performance-repeat.json
```

Create `.toolchain` first if absent. The command exits unsuccessfully if the fit threshold is missed and still writes measured observations. Keep the original evidence file when repeating the run.

## Isolated manual fixture setup

Use the existing [P8.03 isolated device launcher](verification/p803-device.ps1) from the current branch with a private LAN address. The launcher prints a unique project, ignored folder and HTTPS origin. Apply the same certificate fingerprint and trust checks to each test device, then start Expo Go against the printed origin. Use a fresh project for each platform and for each usability participant so earlier sessions cannot alter any results shown to later participants.

```powershell
& .\docs\verification\p803-device.ps1 -LanIp '<private host IPv4>'
# Set these two variables from the exact project and folder printed by that invocation.
$project = '<lineup-p803-device-project>'
$folder = ".toolchain/$project"
$device = @('compose','-p',$project,'--env-file',"$folder/device.env",'-f','compose.yaml','-f',"$folder/compose.yaml")
$env:LINEUP_P906_PASSWORD = (Get-Content -Raw -LiteralPath "$folder/player-password.txt").Trim()
try {
    Get-Content -Raw -LiteralPath docs/verification/p906-manual-seed.py |
        docker @device exec -T -e LINEUP_P906_PASSWORD api python -
    if ($LASTEXITCODE -ne 0) { throw 'P9.06 fixture setup failed' }
} finally {
    Remove-Item Env:LINEUP_P906_PASSWORD -ErrorAction SilentlyContinue
}
```

Keep the printed Copenhagen fixture date. Start Metro from `mobile/` with `EXPO_PUBLIC_API_BASE_URL` set to the printed HTTPS origin and `EXPO_NO_DOTENV=1`, using `npm start -- --clear` on the pinned toolchain. Record a successful Backend health check on every device before starting. The [fixture script](verification/p906-manual-seed.py) checks for the isolated seed database and creates five prepared usability accounts, two managers, a companion Player, venue-specific activities and a historical cancellation notification. A separate disposable PostgreSQL smoke run exercised fixture creation. Credentials remain in the ignored device folder. After an observed session, remove the disposable certificate trust and profile as applicable and retire only the recorded Compose project with `docker @device down -v`.

## NFR-03 first-time user protocol

Recruit five independent representative first-time Players who normally use a supported smartphone. Exclude project contributors and prior LineUp testers. Record participants as P01–P05 with no identifying information. Assign one prepared account `p906-usability-a@example.test` through `p906-usability-e@example.test` and the corresponding `P906 Session A` through `P906 Session E` venue per participant. Each target has identical scheduling, capacity and payment conditions and starts empty. Before handing over the device, verify trusted HTTPS, sign in, select the registered simulated method, and open Discover with cleared filters. Use identical device and start conditions where practicable.

Read this task aloud: “Find the tennis activity at [assigned venue] on [fixture date] and enroll in it. Tell me when you believe your place is booked.” Do not name controls, filters or a navigation sequence. Start timing when the instruction is complete and the participant can act. Stop when My Games shows a held enrollment for the correct activity. A correct enrollment at or before 180 seconds without assistance counts as success. A wrong enrollment, request for help that leads to assistance, abandonment, failure to obtain a place or time over 180 seconds counts as unsuccessful. Record errors, requests for help and service disruptions. Participants may recover from mistakes themselves within the time limit. Fix pre-session setup faults before starting the timer and retain every started attempt.

| Participant | Venue | Seconds | Correct held enrollment | Assistance | Result | Notes |
|---|---|---:|---|---|---|---|
| P01 | Session A | | | | | |
| P02 | Session B | | | | | |
| P03 | Session C | | | | | |
| P04 | Session D | | | | | |
| P05 | Session E | | | | | |

After each attempt, ask how easy finding the activity and enrolling were on a 1–5 scale, what indicated that the place was held, and what was unclear. Keep responses anonymous. Apply the at-least-four-of-five criterion to observed results. This protocol measures first-time use in prepared conditions. Formal UAT and developer walkthroughs have separate evidence.

## NFR-09 paired runtime walkthrough

The historical physical record used an iPhone 17 with iOS 27.2 and Expo Go 58.0.8 over trusted HTTPS. It includes core publication, discovery and enrollment, simulated payment and cancellation observations. It predates the full Phase 9 scenario set. Android and iOS Hermes exports passed at the P9.04 baseline. The Windows host has `Medium_Phone_API_36.1` configured with the Google Play x86-64 image, and Windows Hypervisor Platform is usable. ADB reported no running emulator or attached Android phone during assessment. No fresh device scenarios were observed. [Physical iPhone evidence](P803_DEVICE_CHECK.md#physical-iphone-results) · [Earlier HTTPS and device evidence](EXPO_HTTPS_VERIFICATION.md) · [Build history](TESTING.md#p904-venue-monitoring)

Run the same cases below on one supported iOS version and one supported Android version. The configured AVD is an Android option. Confirm that the chosen Expo/runtime build trusts the isolated HTTPS origin on the chosen device before testing. Record device/model, OS, Expo version, tested commit, fixture project, time and result for each case. Rebuild the isolated project between platforms so both start with the same data. The seeded manager is `p906-manager@example.test` and the companion is `p906-companion@example.test`.

To start the configured emulator from PowerShell, run the launcher below and wait until ADB lists the emulator as `device`. Install or open the compatible Expo Go build in the emulator and open the Metro URL. Verify the isolated certificate fingerprint and install the public CA if supported by that build. Confirm a successful Backend health check with the isolated HTTPS origin before starting the scenarios. If the runtime rejects the CA, record the setup blocker and use a supported Android device/runtime with verified HTTPS trust.

```powershell
$androidSdk = Join-Path $env:LOCALAPPDATA 'Android/Sdk'
& (Join-Path $androidSdk 'emulator/emulator.exe') -avd Medium_Phone_API_36.1
# In a second PowerShell window:
$androidSdk = Join-Path $env:LOCALAPPDATA 'Android/Sdk'
& (Join-Path $androidSdk 'platform-tools/adb.exe') devices
```

| Case | Action | Expected result | iOS | Android |
|---|---|---|---|---|
| R1 | Register a new Player with an unused disposable email, sign out, sign in again, then sign in as Manager. | Valid Player and Manager credentials open the appropriate role views. The Manager cannot use My Games or Player notification controls. | | |
| R2 | As Manager publish tennis on Publication court from 20:00 to 21:00 on the fixture date, with minimum 2, maximum 4 and price 52.50 DKK. Use 19:00 for both deadlines. Open Monitor venue activities. | The published Pending activity appears for Riverside with 0 held places. The other manager sees only Meadow activities. | | |
| R3 | As the newly registered Player use sport `padel`, location `Odense`, and the fixture date together. Open details, then clear the filters. | Combined results show Riverside Padel and exclude Meadow Padel. Details show the Copenhagen schedule and the two separate statuses. Clear restores the Available list. | | |
| R4 | Register and select a simulated method. Join Riverside Padel as the new Player, then sign in as companion and join using the prepared method. Reopen My Games on both accounts. | The first place is held and Pending. The second triggers collection. Both players reach Confirmed and Successful. Owned details show Full at 2/2. Available discovery excludes the full activity. | | |
| R5 | On the companion account open Notifications. Open a confirmation notification and the prepared historical cancellation. Cancel the companion's Padel enrollment from My Games. | Both events link to their published details. The historical activity is unavailable. Cancellation releases a place, preserves confirmation and settles the simulated refund. | | |
| R6 | Refresh Riverside monitoring, background and reopen the app, and switch between both Player accounts and both Managers. | Riverside Padel shows 1/2 and Available after cancellation. Ownership and role data follow the active account and include updated results after foreground verification. | | |
| R7 | While the Riverside manager is in the background, reassign that account to Meadow in the disposable database. Resume and refresh. If a deliberately delayed request is available, also switch accounts while its response is pending. | The revalidated manager sees only Meadow. A superseded response cannot repopulate the prior account's view. Record timing-dependent scenarios as unobserved when the response completes before the switch. | | |

For R7 use `docker @device exec -T db psql -U lineup -d lineup_p803_device -v ON_ERROR_STOP=1` in the exact isolated project and execute:

```sql
UPDATE users
SET authorized_venue_id = (SELECT id FROM venues WHERE name = 'P906 Meadow')
WHERE email = 'p906-manager@example.test' AND role = 'venue_manager';
```

## NFR-12 provider substitution

[ADR-003](ARCHITECTURE.md) defines the payment-provider boundary. `IPaymentProvider` and `SimulatedPaymentProvider` are declared in [payment_provider.py](../backend/app/integrations/payment_provider.py). [main.py](../backend/app/main.py) injects the simulator into the [Payment constructor](../backend/app/modules/payment.py). [EnrollmentConfirmation](../backend/app/enrollment/confirmation.py), [EnrollmentChargeDispatch](../backend/app/enrollment/charge_dispatch.py) and [EnrollmentRecovery](../backend/app/enrollment/recovery.py) cooperate through Payment and its defined outcomes. In the integration test, the same Payment service receives an independent, in-memory `MemoryProvider` and is passed to the existing dispatch and recovery workflows. The substitute uses opaque charge references and process-local replay storage. It never writes to the simulator ledger.

The pinned PostgreSQL test exercises method registration, successful initial confirmation, refund after paid cancellation, suppression after an interrupted late charge, two definitive declines, compensation reversal, and a repeat recovery pass. The final review also simulates a lost response after a charge decision. Recovery resubmits the same request, obtains the original result, and confirms the activity with one effect. Its PostgreSQL assertions verify the public and domain states and an empty simulator ledger. `backend/app/enrollment/`, `backend/app/modules/payment.py`, `backend/app/integrations/payment_provider.py` and runtime composition in `backend/app/main.py` match the base. This demonstrates replaceability for the approved simulated contract. The substitute's process-local storage supports the test scenario, while durability and real provider integration require separate evidence. [Substitution test](../backend/tests/integration/test_provider_substitution.py)

Run the targeted test from the repository root in Git Bash:

```bash
sed 's| -p no:cacheprovider$| -p no:cacheprovider tests/integration/test_provider_substitution.py|' \
  .github/scripts/check-backend.sh | bash
```

The focused provider integration test passed again after the lost-response assertions were added, with warnings treated as errors and zero skips. The backend inventory remains **871 tests**, including **619 PostgreSQL integration cases**, collected in the pinned image. The mobile inventory remains **122 tests** from P9.04. The benchmark was preserved and the review recomputed its statistics from all 100 recorded samples.
