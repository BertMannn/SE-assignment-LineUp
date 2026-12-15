# P8.03 iPhone core workflow

The operator completed the physical iPhone workflow on 12 December 2026 from 06:49 to 07:14 CET on an iPhone 17 with iOS 27.2 and Expo Go 58.0.8. The operator verified the isolated CA fingerprint, installed and trusted the certificate, and confirmed HTTPS backend health. The Windows host served `lineup-p803-device-52dffedc` at `https://192.168.0.205:8447` and Metro at `exp://192.168.0.205:8087`. Fixture preparation used the regular Enrollment and simulator modules with a disposable database.

## Physical iPhone results

| Case | Result | Observed outcome |
|---|---|---|
| A. Publish, join, cancel and refund | Pass | The manager published Basketball with minimum 1, maximum 4, and price 52.50 DKK. A joined and saw initial **Payment processing** with cancellation unavailable, then **Confirmed** and **Successful**. **Keep my place** preserved the enrollment and count of 1/4. Confirming cancellation changed the count to 0/4 while the activity stayed **Confirmed**. **Refund: Resolving** preceded **Refunded** and **Refund: Succeeded**. The cancelled row remained in My Games. |
| B. Unpaid cancellation | Pass | Badminton stayed **Pending** below minimum. Cancellation changed the count from 1/4 to 0/4 and preserved **Pending** confirmation and payment. The app displayed “No charge was collected for this enrollment.” |
| C. Deadlines and availability | Pass | Tennis stayed **Confirmed** with a **Successful** payment and **Closed** enrollment availability. Cancellation was unavailable. Volleyball showed **Cancelled**, **Cancelled by activity**, and 0/4. Neither activity appeared in Discover. |
| D. Payment failure and reversal | Pass | A’s Padel enrollment showed **Holding place**, payment **Processing**, **Reversal: Needs attention**, and the outstanding adjustment notice. B saw **Removed for payment failure** and **Failed**. Cancellation controls were unavailable. The intentionally parked reversal remained outstanding. |
| E. Cancellation response-loss fixture | Pass at UI and ledger level | A confirmed Table Tennis cancellation once. The app showed **Cancelled by player**, 0/4, **Confirmed**, then **Refund: Resolving**, **Refunded** and **Refund: Succeeded**. The operator did not need to submit a second cancellation. The temporary uncertainty message was not captured. |
| F. Account and role isolation | Pass | B saw only Padel and Squash in My Games. A’s Basketball and Table Tennis enrollments were absent. The manager saw Venue, Account and Backend health, with no player cancellation controls. |

Physical Android verification remains outstanding.

## Connect the phone

For a repeat run, create a fresh isolated stack using the instructions below.

1. Connect the iPhone to the same private Wi-Fi as the host. Transfer only `root.cer` from the new project folder to the phone. Compare its SHA-256 fingerprint to the value printed during setup before installing and enabling full trust. The retired run used `AC2BE511B88D9554CFA3BBB80AAA0077FD6B71C57A6362CA702B2593109F454F`. [Fingerprint and trust instructions](EXPO_HTTPS_VERIFICATION.md#controlled-iphone-check)
2. Open the new Metro URL in Expo Go and allow local-network access. In **Backend health**, tap **Check backend** and record the result.
3. Use `p803-manager@example.test`, `p803-a@example.test` and `p803-b@example.test`. Their shared disposable password is in `player-password.txt` in the same ignored project folder. Use **Account → Sign out** between accounts. Record the device model, iOS version, Expo Go version, date and actual outcome for each case.

## Run the scenarios

| Case | On the iPhone | Expected result |
|---|---|---|
| A. Publish, join, cancel and refund | Sign in as manager and publish `basketball` on **Manager publication** for tomorrow in Copenhagen time. Set the minimum to 1, maximum to 4, price to 52.50 DKK, and both deadlines to a future time before the start. Sign in as A, open Basketball in Discover, register or select a simulated method, and tap **Confirm join**. In the owned detail, wait for **Confirmed** and **Successful**. Tap **Cancel enrollment**, then **Keep my place** once. Reopen the confirmation and tap **Confirm cancellation**. | Dismissing leaves one held place. Confirming moves participation to **Cancelled by player** and the count to 0/4 while the activity stays **Confirmed**. An applicable refund may briefly be outstanding before payment becomes **Refunded**. The cancelled row remains in My Games. |
| B. Unpaid cancellation | As A, join **Badminton → Unpaid cancellation**, then confirm cancellation from the owned detail before the deadline. | The count moves from 1/4 to 0/4. The activity and payment stay **Pending** and the detail says no charge was collected. |
| C. Deadlines and availability | As A, open **Tennis → Enrollment closed** and **Volleyball → Expired while pending** from My Games. Refresh each detail. Check that neither activity is listed as available in Discover. | Tennis stays **Confirmed** with a successful simulated payment and **Closed** enrollment. Its cancellation control is unavailable. Volleyball shows **Cancelled** activity, **Cancelled by activity** participation, and no held place. |
| D. Payment failure and reversal | As A, open **Padel → Payment failure and reversal**. Then sign in as B and open the same activity in B’s history. | A’s successful initial charge has a reversal marked **Needs attention** and remains outstanding on manual refresh. B shows **Removed for payment failure** and **Failed**. The fixture intentionally parks the reversal. |
| E. Lost response | As A, open **Table Tennis → Cancellation response loss** in My Games and confirm cancellation once. Refresh if needed. | The first committed response is withheld. The app recovers the owned record through GET and shows **Cancelled by player**, followed by **Refunded**. The uncertainty message may clear before it is visible. The ledger check below verifies one effect. |
| F. Account and role isolation | Sign in as B and check My Games. Sign in as manager and check the available tabs. | B cannot see A’s Basketball or Table Tennis enrollments. The manager has no My Games or cancellation controls. A host HTTPS request independently verifies the cross-owner 404 and the manager 403. |

Use the refresh action if a fast transition leaves an intermediate state hard to observe. Annotate intermediate states as unobserved when appropriate.

## Host evidence and ledger check

The Windows host validated the CA and HTTPS health endpoint and fetched the iOS Metro manifest and development bundle with the isolated HTTPS origin. The host-only Squash fixture returned a withheld response, a committed cancellation on owned GET, the same end timestamp on idempotent POST replay, and a completed refund. A read-only ledger query counted one charge, one refund obligation and one refund for Squash. Table Tennis was still holding a place with one charge and zero refund obligations. The host also verified closure, activity expiry, terminal failure, reversal Needs Attention, and cross-owner and manager rejection. Squash is reserved for host verification. The one-shot response-loss check is reproducible with a fresh stack.

```powershell
py -3.12 docs/verification/p803-host.py https://192.168.0.205:8447 .toolchain/lineup-p803-device-52dffedc
```

After the physical run, the operator queried the isolated database in a read-only transaction. Final review independently repeated the query before cleanup.

| Fixture enrollment | Participation | Successful charges | Refund obligations | Refund operations |
|---|---|---:|---:|---:|
| `76b6ab7b-ae7e-41c5-91ae-87cde0a7d603` · Table Tennis device fixture | `cancelled_by_player` | 1 | 1 | 1 |
| `76b6ab7b-ae7e-41c5-91ae-87cde0a7d604` · Squash host fixture | `cancelled_by_player` | 1 | 1 | 1 |

Both fixtures passed the duplicate-effect check. The proxy’s configured Table Tennis route and first-success interception are visible in the fixture code. Its request logging is disabled, and the set of intercepted paths exists only in process memory with no read-only reporting interface. The loss container produced no logs. The host Squash run independently verified response interception. Table Tennis is verified at the physical UI and ledger levels, with no independent evidence of the response received by the iPhone. [Proxy fixture](verification/p803-loss.py)

The query below is preserved for a fresh run. The recorded project has been retired.

```powershell
$project = 'lineup-p803-device-52dffedc'
$folder = ".toolchain/$project"
$device = @('compose','-p',$project,'--env-file',"$folder/device.env",'-f','compose.yaml','-f',"$folder/compose.yaml")
@'
BEGIN READ ONLY;
SELECT e.id, e.participation_state,
       count(DISTINCT attempt.provider_reference) FILTER (WHERE attempt.state = 'succeeded') AS charges,
       count(DISTINCT pa.id) FILTER (WHERE pa.kind = 'refund') AS refund_obligations,
       count(DISTINCT op.operation_key) AS refunds
FROM enrollments e
JOIN payments p ON p.enrollment_id = e.id
JOIN payment_attempts attempt ON attempt.payment_id = p.id
LEFT JOIN payment_adjustments pa ON pa.charge_attempt_id = attempt.id
LEFT JOIN sim_provider_operations op ON op.target_charge_key = attempt.provider_reference AND op.kind = 'refund'
WHERE e.id IN ('76b6ab7b-ae7e-41c5-91ae-87cde0a7d603', '76b6ab7b-ae7e-41c5-91ae-87cde0a7d604')
GROUP BY e.id, e.participation_state
ORDER BY e.id;
COMMIT;
'@ | docker @device exec -T db psql -U lineup -d lineup_p803_device -v ON_ERROR_STOP=1
```

## Recreate or retire the setup

The final review stopped the dedicated Metro process and removed the named project’s Docker containers, networks, volumes, image, and ignored folder. Before-and-after checks verified that the original development project’s container and volume inventory and public CA fingerprint were unchanged. Removal of the isolated certificate profile and trust on the iPhone is unconfirmed.

The fixtures have finite enrollment and cancellation windows. If the LAN address changes or the fixtures have aged out, create a fresh device project with `.\docs\verification\p803-device.ps1 -LanIp '<private-LAN-IPv4>' -Port 8447`. Substitute the host LAN address and choose a different port if 8447 is in use. Trust only the new project’s public certificate. Use the pinned Node and npm versions and start Expo Go Metro in `mobile/` with `EXPO_NO_DOTENV=1`, `EXPO_PUBLIC_API_BASE_URL` set to the printed HTTPS origin, and `REACT_NATIVE_PACKAGER_HOSTNAME` set to the same LAN address. Run `node node_modules/expo/bin/cli start --go --lan --port 8087`.

After results are recorded, stop the dedicated Metro process and turn off full trust and remove the isolated certificate profile on the phone. Confirm that `$project` is the disposable P8.03 project before running `docker @device down --volumes --rmi local`. Remove its ignored folder, including its disposable password, after capturing evidence. Keep the original development project and CA intact. [Certificate removal instructions](LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go)
