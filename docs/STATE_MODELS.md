# LineUp state models and business-rule decisions

This document records the approved Task 1.3.2 design and its recovery clarifications. The FR, NFR, UC, and ADR references identify the original [requirements](REQUIREMENTS.md), [use cases](USE_CASES.md), and [architecture](ARCHITECTURE.md). The state names, race resolution, and operational policies are the later design decisions. See [Domain model](DOMAIN_MODEL.md) for entities and ownership.

## Activity and confirmation run

```mermaid
stateDiagram-v2
    [*] --> Pending: Authorized publication
    Pending --> PaymentProcessing: Accept threshold enrollment and start run
    PaymentProcessing --> Confirmed: Cohort paid before deadline
    PaymentProcessing --> Pending: Failed run settled before deadline
    Pending --> Cancelled: Enrollment deadline reached
    PaymentProcessing --> Cancelled: Enrollment deadline reached
```

| Activity transition | Trigger, guard, and action | Traceability |
|---|---|---|
| New → Pending | Publish for an eligible court at an authorized venue. Check schedule, overlap, participant limits, and deadlines. | FR-04, FR-09–11, FR-47–49, NFR-11, UC-05 |
| Pending → Payment Processing | The threshold enrollment is accepted and enters processing in the same indivisible operation. Create one run with exactly the minimum number of held enrollments and one Payment each. Block joins and player cancellations while processing. | FR-18–21, FR-28–29, FR-50–52, NFR-06, UC-01 |
| Payment Processing → Confirmed | Every required charge is known successful, the run is collecting, and confirmation takes effect before the deadline. Complete the run and confirm together. | FR-31, NFR-13 |
| Payment Processing → Pending | A terminal failure released at least one place. All submitted outcomes and required reversals are settled before expiry. Remaining enrollments keep their places. Keep the processing gate until compensation settles or expiry cancels the activity. | FR-38–39, FR-45–46, FR-51–52, NFR-13 |
| Pending or Payment Processing → Cancelled | At the deadline the activity is still unconfirmed. Close enrollment, cancel remaining held enrollments, and stop further initial collection. Resolve outstanding charge outcomes and reverse successes. | FR-25–26, FR-44–45, NFR-13 |
| Confirmed → Confirmed | Expiry closes enrollment. Late joins, their payment outcomes, and permitted cancellations affect individual records and counts while preserving confirmation. | FR-25, FR-38–42, UC-01, UC-06–07 |

```mermaid
stateDiagram-v2
    [*] --> Collecting: Freeze threshold cohort
    Collecting --> Succeeded: Confirm before deadline
    Collecting --> Compensating: Cohort resolves with terminal failure
    Collecting --> Compensating: Deadline expires
    Compensating --> Unsuccessful: All outcomes and reversals settled
```

| Run transition | Trigger, guard, and action | Traceability |
|---|---|---|
| New → Collecting | Start one workflow per member of the exact threshold cohort. A terminal decline removes the failed enrollment and makes confirmation impossible for this run. Finish the other initiated workflows, including their permitted additional attempts, unless expiry intervenes. | FR-29, FR-37–39, FR-50–52, UC-01 |
| Collecting → Succeeded | All cohort payments succeeded and Activity enters Confirmed before expiry. | FR-31, NFR-13 |
| Collecting → Compensating | The cohort resolves with terminal failure, or expiry abandons the run. On expiry, stop new charges and additional attempts. Reconcile all potentially submitted charges and request a full reversal for every success, including one discovered after expiry. | FR-25–26, FR-37–39, FR-45, NFR-13 |
| Compensating → Unsuccessful | All charges are resolved or safely suppressed, and all required reversals succeeded. Before expiry the activity returns to Pending under FR-46. Expiry during compensation cancels the activity and leaves the run recoverable until settled. | FR-25–26, FR-45–46, NFR-13 |

At the threshold the cohort starts at the minimum. During processing players cannot join or cancel. Terminal payment failure that removes at least one enrollment therefore leaves fewer than the minimum, satisfying the FR-46 count guard. Expiry can abandon a run without a removal and instead follows FR-26.

## Enrollment availability and participation

| Window or gate | Trigger, guard, and action | Traceability |
|---|---|---|
| Open | A published, non-cancelled activity is before its enrollment deadline. To join, it must also be Pending or Confirmed, have a free place, and the player must be authenticated, have their own registered method, and have no held enrollment for the activity. | FR-13, FR-18–20, FR-41, FR-44, UC-01, UC-04 |
| Open → Closed | Close permanently for the activity at its enrollment deadline or cancellation. | FR-25–26, FR-44 |
| Processing gate and Full gate | Initial Payment Processing blocks joins despite an open window. Full means held places equal activity capacity. Release a place when an eligible cancellation or terminal failure occurs. Availability still depends on the window and processing gate. | FR-20–22, FR-38–39, FR-50–51, NFR-06 |

| Participation transition | Trigger, guard, and action | Traceability |
|---|---|---|
| New → Holding Place | Accept an eligible player and method. Create a fresh record on each eligible rejoin. A rejected request leaves existing records and count unchanged. | FR-18–21, FR-27, NFR-06, NFR-08, UC-01 |
| Holding Place → Cancelled by Player | Accept before the cancellation deadline outside initial activity processing. Release the place immediately. Refund paid charges. For unresolved late-join collection, stop additional collection, reconcile, and refund any success. Activity remains Confirmed if already confirmed. | FR-21, FR-24, FR-40–42, FR-52, UC-06 |
| Holding Place → Removed for Payment Failure | The additional attempt definitively declines while the enrollment still holds a place. Release that place once and retain the record. | FR-37–39, UC-01 |
| Holding Place → Cancelled by Activity | Expiry cancels the unconfirmed activity. Release its remaining places and retain all history. Preserve any participation reason already recorded for a terminal enrollment. | FR-25–26, FR-45, NFR-13, UC-07 |

An in-progress late-join payment does not block eligible player cancellation. The first valid participation transition takes effect once. A timely cancellation remains effective when a payment outcome arrives later. A confirmed activity may accept player cancellations after the enrollment window closes if its cancellation deadline is still open.

## Payment collection and adjustments

```mermaid
stateDiagram-v2
    [*] --> Ready: Create original or additional attempt
    Ready --> InFlight: Record before possible submission
    InFlight --> Succeeded: Confirm charge
    InFlight --> Declined: Confirm decline
    Ready --> Suppressed: Stop while guaranteed unsent
    InFlight --> Suppressed: Confirm key cannot charge
```

In Flight also covers unknown outcomes. An attempt can succeed even after a stop has been requested, in which case the refund or reversal takes effect through its own lifecycle.

| Model and transition | Trigger, guard, and action | Traceability |
|---|---|---|
| Payment: New → Queued → Collecting | An initial run starts, or an already-confirmed activity accepts a new enrollment. Start the original attempt on the enrollment's selected method. Below the threshold there is no initial collection. | FR-27–29, FR-41, FR-50 |
| Attempt: Ready → In Flight → Succeeded or Declined | Record a recoverable In Flight attempt before any possible submission. Submit under its stable identity. A definitive result sets the outcome. A timeout or interrupted response remains In Flight until reconciled. | FR-30, NFR-07, NFR-13 |
| Payment: Collecting → Collecting | A definitive original decline automatically starts one immediate additional attempt with the same method and its own identity, while collection remains authorized. Unknown results and delivery retries keep the original attempt identity. | FR-37, NFR-07 |
| Payment: Collecting → Succeeded or Failed | One successful charge completes collection. Definitive decline of the additional attempt fails collection and removes the enrollment if still holding a place. | FR-30–31, FR-38–39 |
| Payment: Queued or Collecting → Stopping → Stopped or Succeeded | An accepted late-join cancellation or initial-run expiry stops new submissions. Suppress a Ready attempt only if it cannot be submitted, and resolve or obtain a no-charge guarantee for a potentially submitted attempt before marking it Suppressed. If any charge succeeded, retain that outcome and create the owed refund or reversal. | FR-24–26, FR-40, FR-45, NFR-07, NFR-13 |
| Adjustment: New → Requested → Resolving → Succeeded | Request the full amount against the exact successful charge. Use Refund for eligible player cancellation and Reversal for the unsuccessful initial run. Submit or reconcile under the same adjustment identity and mark success only on provider confirmation. | FR-30, FR-40, FR-45, NFR-07, NFR-13, UC-01, UC-06 |
| Adjustment: Resolving → Resolving or Needs Attention | Retry transient failures or reconcile unknown outcomes under the same identity. A definitive non-retryable error stays visible and outstanding as Needs Attention. After the cause is corrected, resume the same adjustment. An unsettled reversal prevents the run from finishing. | FR-40, FR-45, NFR-07, NFR-13 |

Enrollment payment status reflects the current workflow and its required compensation. The FR-30 status and its underlying outcomes remain available when viewing the enrollment (FR-23, FR-30, FR-32, UC-07).

| FR-30 status | When reported |
|---|---|
| Pending | Collection has not begun or was stopped without a charge or terminal failure. A terminal participation state shows whether the enrollment still holds a place. |
| Processing | Collection is queued, active, or unresolved, or a required adjustment is outstanding. Show the outstanding adjustment and its outcome where needed, including Needs Attention. |
| Successful | The current charge succeeded and no adjustment is owed. The activity still needs a successful cohort outcome to confirm. |
| Failed | The additional attempt definitively declined before the workflow was stopped. |
| Reversed / Refunded | The adjustment succeeded. A surviving enrollment shows Reversed after compensation until a new threshold crossing starts a fresh workflow. Its earlier payment history remains available. |

## Timing, recovery, and scheduling policies

- **Deadlines and timezone.** Compare absolute instants using a fresh database clock reading at the final guarded decision under the activity lock. A guarded decision before the deadline is effective if its transaction subsequently commits, even if commit finishes after the cutoff. At equality or later, the deadline wins, including after a lock wait or before a scheduler pass. Interpret venue schedules in `Europe/Copenhagen`, reject nonexistent local times, and require disambiguation of repeated local times. Join and initial confirmation use the enrollment deadline, and player cancellation uses its own deadline. Either deadline may equal activity start. A charge discovered after initial-run expiry is reversed even if it succeeded before expiry. See the [database design](DATABASE_DESIGN.md) for verification scenarios. (FR-24–26, FR-31, FR-44–49)
- **Court intervals.** Use half-open intervals `[start, end)`. Adjacent activities may share an endpoint. Reject intersecting intervals on the same court for published activities that are not Cancelled. Cancellation frees the court while any compensation is still recoverable. A confirmed activity continues to occupy its slot after enrollment closes. (FR-09–11, FR-25–26, FR-49, UC-05)
- **Submission and stop race.** A state check before a provider call is insufficient. Preserve every potentially submitted attempt before dispatch. Ordered stop and provider operations must either establish a final no-charge outcome or recover the resulting charge, even if submission races with cancellation or expiry. After stopping, use reconciliation that cannot create a charge. Any success that wins the race is refunded or reversed under the applicable rule. (FR-24–26, FR-40, FR-45, NFR-07, NFR-13)
- **Durable simulator and restart.** Payment Integration provides `IPaymentProvider` and Payment requires it. Enrollment coordinates recovery through `IPayment` and applies returned outcomes in a fresh transaction. Startup and periodic recovery enter through `IEnrollment`. Payment has no dependency on Enrollment. Replay only the same identity while collection is authorized. An unknown outcome cannot authorize a new attempt. (ADR-001, ADR-003, NFR-07, NFR-12–13)
- **Idempotency and visibility.** An original attempt and its legitimate additional attempt have distinct identities. Each full compensation of a successful charge has one identity. Duplicate delivery reuses the same operation. Outstanding adjustment failures remain visible in payment status and operational evidence. No administrative support interface is part of this design. (FR-30, FR-32, FR-37, FR-40, FR-45, NFR-07, NFR-13)
- **Authoritative facts.** Prefer deriving held count, remaining places, full state, enrollment availability, and FR-30 status from authoritative enrollment, activity, and payment records. Persist independently meaningful lifecycle facts, including run settlement even after activity cancellation. (FR-17–26, FR-30–32, NFR-06, NFR-13)

## Consistency scenarios

These are verification targets. See [Testing](TESTING.md) for fit criteria.

| Scenario | Expected result |
|---|---|
| Concurrent joins at the threshold | One exact-minimum run. An original decline followed by a successful additional attempt can still confirm before expiry when all required payments succeed. |
| Additional attempt declines | One place is released. Reverse all successes. If settlement completes before expiry, reopen to Pending. Survivors show Reversed until a fresh run starts. |
| Expiry races with an unresolved submission | Cancel activity and held enrollments. Resolve or safely suppress the submission. A late success is reversed once and cannot confirm the activity. |
| Eligible cancellation races with a confirmed-activity charge | Release the place and stop additional collection. An unresolved successful charge is refunded exactly once, and the activity remains Confirmed. |
| Restart after provider effect but before local recording | Recover the existing outcome by its operation identity. Duplicate deliveries create at most one successful charge or adjustment. A failed adjustment remains outstanding until resolved. |
| Scheduling and counts | Adjacent court slots are allowed, overlapping live slots are rejected, and cancelled slots are reusable. Concurrent last-place joins admit at most one, and failed enrollment requests leave existing counts and records unchanged. |
