# P7.06 iPhone verification

The host setup uses the regular API image, a new PostgreSQL database and a dedicated Caddy CA. The isolated proxy withholds the first successful Join response for the table-tennis activity after the backend has committed it. The simulator and the public API use their regular configuration. [Caddy response interception](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#intercepting-responses)

For the recorded Windows run, project `lineup-p706-device-5acc16c4` served trusted HTTPS at `https://192.168.0.205:8446` and the iOS development bundle at `exp://192.168.0.205:8086`. The operator verified the DER public root fingerprint before installation. It was `F2B631121F97795983A9E4527C5B62B6061F6F680CB78685B08F89051F18E751`.

## Physical iPhone results

The operator reported nine passing checkpoints on 12 December 2026, approximately 04:59–05:14 CET. The exact iPhone model, iOS version, and Expo Go version are unconfirmed. Physical Android verification was outside this run.

| Checkpoint | Observed result |
|---|---|
| Badminton below minimum | Count moved from 0/4 to 1/4 at a minimum of 2 and price of 52.50 DKK. Participation held a place. Confirmation and payment both showed Pending. |
| Basketball threshold | Count moved from 0/4 to 1/4 at a minimum of 1. Confirmation showed Confirmed and payment showed Successful. |
| Confirmed Tennis late join | Count moved from 1/4 to 2/4. The activity stayed Confirmed and payment showed Successful. |
| Table Tennis response loss | The app reported an unknown outcome, retained the original activity and method, and offered Check original join and Retry original join. |
| Expo Go restart | After terminating and reopening Expo Go, the unresolved request appeared in My Games. |
| Account isolation | Player B saw the seeded Tennis enrollment and had no access to Player A's history or recovery controls. |
| Recovery as Player A | The unresolved request reappeared. Retry original join opened the successful enrollment, the count stayed 1/4, and the recovery item disappeared. |
| Foreground and manual refresh | The operator confirmed both worked. The enrollment details stayed correct and the screen offered no cancellation action. |
| PostgreSQL Table Tennis check | The operator's documented query returned one enrollment and one associated simulated ledger charge. |

The physical check established the final payment and confirmation statuses. Intermediate Processing and matching PUT redelivery remain automated evidence. The device recovery may have resolved through the original enrollment GET. The committed Table Tennis enrollment and its unresolved request were both visible before explicit recovery. The recovery control remained available and disappeared after the result was resolved.

## Read-only database evidence before cleanup

The final review independently queried `lineup_p706_device` in a read-only transaction. It found two players, four activities, five held enrollments, three confirmation runs, four payments, four attempts, four simulated ledger operations, and zero adjustments. Those rows matched the fixture and device scenarios.

| Player | Sport | Confirmation | Enrollments | Payments | Attempts | Ledger charges |
|---|---|---|---:|---:|---:|---:|
| A | Badminton | Pending | 1 | 0 | 0 | 0 |
| A | Basketball | Confirmed | 1 | 1 | 1 | 1 |
| A | Table Tennis | Confirmed | 1 | 1 | 1 | 1 |
| A | Tennis | Confirmed | 1 | 1 | 1 | 1 |
| B | Tennis | Confirmed | 1 | 1 | 1 | 1 |

The independent query for activity `76b6ab7b-ae7e-41c5-91ae-87cde0a7d606` returned one enrollment and one simulated ledger charge.

## Set up the device environment

1. Connect the iPhone and Windows host to the same private Wi-Fi. Identify the host's LAN IPv4 with `ipconfig`. From the repository root, run the following command using that address. The script starts a uniquely named Compose project, migrates and seeds its database, exports its public CA and verifies the HTTPS health response from Windows.

   ```powershell
   .\docs\verification\p706-device.ps1 -LanIp 192.168.0.205 -Port 8446
   ```

2. Record the printed device project and files directory. Transfer only `root.cer` from that directory to the phone. Match its SHA-256 to the printed hash, install the profile and enable full trust for this isolated CA. [Fingerprint and trust procedure](EXPO_HTTPS_VERIFICATION.md#controlled-iphone-check)
3. Use Node 22.23.5 and npm 11.17.0. If the device files directory contains the verified `mobile` copy, run Metro there. Otherwise run `npm.cmd ci --engine-strict` in the repository's `mobile/` directory and run Metro from there. Use the actual host IP and port from setup.

   ```powershell
   $env:EXPO_NO_DOTENV = '1'
   $env:EXPO_PUBLIC_API_BASE_URL = 'https://192.168.0.205:8446'
   $env:REACT_NATIVE_PACKAGER_HOSTNAME = '192.168.0.205'
   node node_modules/expo/bin/cli start --go --lan --port 8086
   ```

4. Open the Metro URL or scan its QR code in Expo Go and allow local-network access. **Backend health → Check backend** should report **Backend is responding**. At the sign-in screen use the disposable accounts `p706-a@example.test` and `p706-b@example.test`. Their shared fixture password is in `player-password.txt` in the printed device files directory. Keep it local.

## Run the scenarios

| Case | Action | Expected result |
|---|---|---|
| Below minimum | Sign in as Player A. Open **Badminton → Payment methods**, register and select a simulated method, return, then tap **Confirm join**. | My Games opens the enrollment. It holds a place and shows Pending confirmation and Pending payment. One of the two minimum places is held. |
| Threshold | Back in Discover, open **Basketball** and tap **Confirm join** with the same method. | This join reaches the minimum. The detail may briefly show Processing before becoming Confirmed and Successful. Use **Refresh enrollments** and check the same record in the history. |
| Confirmed late join | In Discover, open **Tennis**, which already has one paid player. Review the immediate payment notice and confirm. | A separate enrollment holds a place alongside the original player. The activity remains Confirmed and payment reaches Successful. |
| Lost response and restart | Join **Table Tennis** once. After the uncertainty message, swipe Expo Go away and reopen the same project. Go to **My Games** and tap **Retry original join**. | The original operation is visible. The client looks up the original enrollment and displays it. The activity and method are those from the original request. The device does not offer a fresh join for the outstanding activity while its identity is unresolved. |
| Account isolation | After the Table Tennis uncertainty message, sign out before recovering it. Sign in as Player B and open **My Games**. Then sign back in as Player A to complete recovery. | Player B sees only the seeded Tennis enrollment. Player A's original Table Tennis request reappears when Player A returns. |
| Foreground refresh | Open an enrollment, background Expo Go, then reopen it. Try a manual refresh. | The app revalidates the session and refreshes the enrollment after returning. No cancellation action is available in this slice. |

After Table Tennis reaches Successful, verify the activity has exactly one enrollment and one simulated ledger charge. Substitute the printed project and folder values before running these commands from the repository root.

```powershell
$project = '<printed device project>'
$folder = ".toolchain/$project"
$device = @('compose','-p',$project,'--env-file',"$folder/device.env",'-f','compose.yaml','-f',"$folder/compose.yaml")
@'
SELECT count(DISTINCT e.id) AS enrollments, count(DISTINCT op.operation_key) AS ledger_charges
FROM enrollments e
LEFT JOIN payments p ON p.enrollment_id = e.id
LEFT JOIN payment_attempts a ON a.payment_id = p.id
LEFT JOIN sim_provider_operations op ON op.operation_key = a.provider_reference AND op.kind = 'charge'
WHERE e.activity_id = '76b6ab7b-ae7e-41c5-91ae-87cde0a7d606';
'@ | docker @device exec -T db psql -U lineup -d lineup_p706_device -v ON_ERROR_STOP=1
```

Record device and Expo Go versions, the date, actual outcomes, and any unexpected result. Automated and host checks do not establish this device result.

## Clean up

The final review stopped the dedicated Metro listener on port 8086 and removed the named device project's Compose containers, volumes, networks, local image, and ignored files. Other containers were preserved. Removal of the isolated CA from the iPhone is unconfirmed.

Stop the device Metro session. For the prepared background session, `metro.pid` in the device files directory identifies the process started for port 8086. Confirm it still belongs to that session before stopping it. Turn off full trust and remove the isolated certificate profile on the phone. Confirm that `$project` is the uniquely named `lineup-p706-device-…` project before running `docker @device down --volumes --rmi local`. This removes the device fixture database, CA, and project image. Remove its ignored device files directory after testing, including the fixture password. [Certificate removal](LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go)
