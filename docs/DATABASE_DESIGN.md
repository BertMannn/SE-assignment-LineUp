# LineUp database and concurrency design

This document records approved Tasks 1.3.3 and 1.3.4 and their clarifications. The [requirements](REQUIREMENTS.md) and [architecture and ADRs](ARCHITECTURE.md) remain authoritative for scope and component dependencies. See [Domain model](DOMAIN_MODEL.md) for ownership and [State models](STATE_MODELS.md) for lifecycle semantics. This is a logical PostgreSQL design.

## Tables and values

The schema has **ten domain tables and one integration-owned simulator table**. Every column is required unless marked nullable. Each domain table uses an immutable `id uuid` primary key. Foreign keys restrict deletion and preserve identity. Lifecycle changes retain enrollment, payment, and compensation history. Record timestamps as `timestamptz`. Interpret venue scheduling in `Europe/Copenhagen`; derive the local date from the start instant. Store nonnegative amounts in integer DKK minor units. A zero price uses the same simulated collection workflow.

| Domain table | Columns other than the primary key | Responsibility and traceability |
|---|---|---|
| `venues` | `name text`, `location text`, `contact_information text` nullable, `supported_sports text[]` (empty when unspecified) | Preconfigured venue and descriptive seed data. FR-04–06, FR-09, FR-17, NFR-11, UC-04–05 |
| `users` | `email text` normalized and unique, `password_hash text`, `role text`, `authorized_venue_id uuid` nullable FK → venues | One role per account. A manager requires one venue; a player has none. FR-01, FR-03–04, NFR-04, NFR-11, UC-02–03, UC-05 |
| `courts` | `venue_id uuid` FK → venues, `label text`, `kind text` (court, field), `sport_type text` nullable, `participant_capacity integer` nullable and positive when known | The scheduling resource. Sport type and facility capacity describe the seed data. Activity maximum governs enrollment. FR-07–11, FR-17, FR-20, UC-04–05 |
| `activities` | `court_id uuid` FK → courts, `sport text`, `starts_at timestamptz`, `ends_at timestamptz`, `enrollment_deadline_at timestamptz`, `cancellation_deadline_at timestamptz`, `minimum_participants integer`, `maximum_participants integer`, `price_minor bigint`, `confirmation_state text` | Publication, discovery, and activity lifecycle. FR-09–11, FR-13–14, FR-17, FR-20, FR-25–26, FR-31, FR-42, FR-47–52, UC-01, UC-04–05 |
| `payment_methods` | `player_id uuid` FK → users, `provider_reference text` unique, `registered_at timestamptz` | Opaque simulated reference owned by the player. FR-18, FR-27, NFR-05, UC-01, UC-10 |
| `enrollments` | `activity_id uuid` FK → activities, `player_id uuid` FK → users, `payment_method_id uuid`, `participation_state text`, `accepted_at timestamptz`, `ended_at timestamptz` nullable. Composite FK `(payment_method_id, player_id)` → payment_methods `(id, player_id)`. | Held place and participation history. FR-18–24, FR-38–39, FR-44, FR-51–52, NFR-06, NFR-08, UC-01, UC-06–07 |
| `confirmation_runs` | `activity_id uuid` FK → activities, `state text`, `failure_reason text` nullable (`payment_failure`, `deadline_expired`), `started_at timestamptz`, `settled_at timestamptz` nullable | One initial cohort and its settlement. FR-29–31, FR-45–46, FR-50–52, NFR-13, UC-01 |
| `payments` | `enrollment_id uuid` FK → enrollments, `confirmation_run_id uuid` nullable FK → confirmation_runs, `sequence_no integer` positive, `amount_minor bigint`, `state text`, `created_at timestamptz` | One collection workflow and price snapshot. A null run identifies a confirmed-activity join. FR-28–31, FR-37, FR-41, FR-45–46, NFR-07, NFR-13, UC-01, UC-07 |
| `payment_attempts` | `payment_id uuid` FK → payments, `attempt_no smallint`, `state text`, `created_at timestamptz`, `dispatch_started_at timestamptz` nullable, `resolved_at timestamptz` nullable, `provider_reference text` nullable | Original or additional charge and stable operation identity. FR-30, FR-37–39, FR-45, NFR-07, NFR-13, UC-01 |
| `payment_adjustments` | `charge_attempt_id uuid` unique FK → payment_attempts, `kind text` (refund, reversal), `state text`, `requested_at timestamptz`, `completed_at timestamptz` nullable, `provider_reference text` nullable, `last_error_code text` nullable | Full compensation of the exact charge. Derive the amount from its Payment. FR-30, FR-40, FR-45, NFR-07, NFR-13, UC-01, UC-06–07 |

Seeded venue and court attributes preserve the descriptive information from FR-05–08. Facility administration remains outside the prototype. Failed-login tracking is deferred to its Should-have task (NFR-01, UC-03).

P9.03 adds `notifications` with `id uuid`, `enrollment_id uuid` referencing the durable enrollment, `type text` constrained to the three approved events, and `created_at timestamptz`. The enrollment supplies the recipient and activity identity. A unique constraint on `(enrollment_id, type)` deduplicates replay without collapsing separate enrollments or event types. FR-33–35, FR-43, UC-08, ADR-002.

```mermaid
erDiagram
    VENUES o|--o{ USERS : authorizes
    VENUES ||--o{ COURTS : contains
    COURTS ||--o{ ACTIVITIES : hosts
    USERS ||--o{ PAYMENT_METHODS : registers
    USERS ||--o{ ENROLLMENTS : participates
    ACTIVITIES ||--o{ ENROLLMENTS : has
    PAYMENT_METHODS ||--o{ ENROLLMENTS : selected_for
    ACTIVITIES ||--o{ CONFIRMATION_RUNS : has
    ENROLLMENTS ||--o{ PAYMENTS : has
    CONFIRMATION_RUNS o|--|{ PAYMENTS : groups
    PAYMENTS ||--o{ PAYMENT_ATTEMPTS : contains
    PAYMENT_ATTEMPTS ||--o| PAYMENT_ADJUSTMENTS : compensated_by
    SIM_PROVIDER_OPERATIONS o|--o| SIM_PROVIDER_OPERATIONS : charge_compensated_by
```

### Persisted and derived lifecycle data

| Record | Checked state values |
|---|---|
| Activity | `pending`, `payment_processing`, `confirmed`, `cancelled` |
| Enrollment participation | `holding_place`, `cancelled_by_player`, `removed_for_payment_failure`, `cancelled_by_activity` |
| ConfirmationRun | `collecting`, `compensating`, `succeeded`, `unsuccessful` |
| Payment workflow | `queued`, `collecting`, `stopping`, `stopped`, `succeeded`, `failed` |
| PaymentAttempt | `ready`, `in_flight`, `succeeded`, `declined`, `suppressed` |
| PaymentAdjustment | `requested`, `resolving`, `succeeded`, `needs_attention` |

Derive participant count from held enrollments, remaining capacity from maximum less that count, and enrollment availability from confirmation, deadline, and capacity. Apply user eligibility separately. Derive FR-30 status from the latest Payment by sequence and its charge and adjustment outcomes. An owed adjustment remains Processing with its adjustment state visible. A reversal remains in history after a fresh Payment starts. Persist the workflow stop decision even while the provider outcome is unknown. (FR-13, FR-17–26, FR-30–32, FR-41–42, NFR-06, NFR-13)

### Integrity and indexes

| Direct PostgreSQL guard | Enforcement |
|---|---|
| Account, schedule, and lifecycle shape | Check roles and venue assignment, allowed states and kinds, positive participant limits with minimum ≤ maximum, start < end, each deadline ≤ start, and nonnegative amounts. Held enrollments have no end time; terminal enrollments have an end time at or after acceptance. Require a run termination reason in Compensating and Unsuccessful and a settlement time in terminal phases. |
| One held enrollment and one unsettled run | Partial unique indexes on `(activity_id, player_id)` for Holding Place and on `activity_id` for Collecting or Compensating runs. |
| Payment method ownership | Unique candidate key `payment_methods(id, player_id)` supports the composite Enrollment FK. |
| Payment identity and order | Unique `(confirmation_run_id, enrollment_id)` for run payments, partial unique `enrollment_id` for runless payments, unique `(enrollment_id, sequence_no)` for workflow history. |
| Attempt and adjustment limits | Check attempt number is 1 or 2. Uniquely constrain `(payment_id, attempt_no)`, with a partial unique `payment_id` for successful attempts. Unique `charge_attempt_id` permits one logical full adjustment per successful charge. |
| Same-court overlap | Partial GiST exclusion for non-cancelled activities on equal court UUIDs and overlapping `tstzrange` expressions over `[starts_at, ends_at)`. Use `btree_gist` for UUID equality. Adjacent slots are compatible. |

Additional indexes support My Games (`enrollments(player_id, accepted_at)`), venue selectors (`courts(venue_id)`), payment method selection (`payment_methods(player_id)`), sport discovery (`activities(sport, starts_at)`), and expiry (partial `activities(enrollment_deadline_at)` for Pending and Payment Processing). The held enrollment index supports counting by activity. The cohort unique index supports reads by run. Start recovery with bounded scans and add targeted work indexes only if verification shows a need. (FR-11, FR-13–14, FR-18–21, FR-23, FR-25–27, NFR-02, NFR-06–08, ADR-002)

Business transactions enforce actor role and venue authority, aggregate capacity, same-activity cohort membership and exact threshold size, validated state transitions, and full compensation of successful charges. The second attempt requires the original attempt's definitive decline both when creating it and before dispatch. The state and ordinal constraints alone cannot stop two provider keys from charging. Apply FR-26 before an affected publication's overlap check so an expired unconfirmed activity frees its court. (FR-04, FR-11, FR-18–21, FR-25–31, FR-37–46, NFR-06–08, NFR-11, NFR-13)

P5.01 implements the PaymentMethod and Enrollment tables in `0003_availability_data`. The Activity read groups `holding_place` rows with their activity and takes a single PostgreSQL statement timestamp for the entire projection. An explicit reference instant can override that timestamp for deterministic evaluation. The remainder preserves a negative result if stored held rows exceed the maximum. The Full gate applies at or above maximum capacity after the cancellation, deadline and processing gates. Admission takes the activity lock before the fresh read and enforces aggregate capacity inside that transaction. [Schema and read setup](DATA_ACCESS_SETUP.md#enrollment-and-availability-data)

P7.01 implements ConfirmationRun, Payment, and PaymentAttempt in `0004_confirmation_cohort`. The threshold transaction establishes same-activity membership, exact cohort size, and the next payment sequence per enrollment under the activity lock. PostgreSQL enforces the row-level lifecycle shape, restrictive foreign keys, and uniqueness rules for these three tables. [Threshold preparation](DATA_ACCESS_SETUP.md#prepare-initial-confirmation-at-the-threshold)

## Transaction ownership and operation boundaries

Use PostgreSQL **Read Committed**. The coordinating use case owns one SQLAlchemy session and transaction per domain phase. Collaborating modules use its transaction through data access and never independently commit. Keep a session local to one request or background task. Preparation and result application use separate transactions. All provider calls occur after the domain transaction commits.

For activity changes, acquire `FOR NO KEY UPDATE` on Activity, then freshly read its state and child rows. No child is written before locking its activity. For publication, lock Court first, then affected activities in UUID order. Ordinary activity workflows never acquire Court afterward. Process multiple children in stable ID order within each table. Candidate scans supply IDs; reread all guards after locking. The provider ledger uses independent transactions and takes no domain row locks. (ADR-001–003, NFR-06–08, NFR-13)

**Deadline ordering.** Evaluate a fresh database clock reading at the final guarded decision under the activity lock. Eligibility is determined at that instant, provided the transaction subsequently commits. A before-cutoff decision remains valid if commit completes after the cutoff. At equality or later the deadline wins. Provider timestamps, request arrival, and a delayed scheduler do not determine eligibility. Join and confirmation use the enrollment deadline; player cancellation uses its own deadline. (FR-24–26, FR-31, FR-44–46)

| Operation and transaction owner | Atomic domain changes and boundaries |
|---|---|
| Publish — coordinating publication use case through `IActivity` and `IEnrollment` | Activity validates manager and scheduling guards and locks court and relevant activity rows. The coordinator delegates relevant expiry to Enrollment, then delegates the Pending insert to Activity in the same transaction. GiST arbitrates overlap. Start provider work arising from expiry after commit. The API layer already uses both interfaces. Activity has no dependency on Enrollment. (FR-04, FR-09–11, FR-25–26, FR-47–49, NFR-11, UC-05, ADR-001) |
| Join below minimum or for the last place — Enrollment | Lock activity, check eligibility, read fresh held count, and insert one held enrollment. A rejected request leaves enrollments unchanged. The partial unique index guards duplicate held places. (FR-18–21, FR-27–28, FR-44, FR-51, NFR-06, NFR-08, UC-01) |
| Join at threshold or join Confirmed — Enrollment | For the threshold, commit enrollment, Payment Processing, exact cohort, one queued Payment and Ready original attempt per member together. For Confirmed, commit enrollment and its standalone queued payment and Ready attempt together. Wake processing after commit. (FR-28–31, FR-41, FR-50–52, NFR-13, UC-01) |
| Prepare charge and apply result — Enrollment coordinates Payment | Under the activity lock, check collection authorization and commit In Flight before submission. Execute via Payment after commit. Apply the result under the activity lock in a fresh transaction. A definitive first decline may authorize exactly one automatic additional attempt using the same method. A definitive second decline releases its held place once. (FR-29–30, FR-37–39, FR-41, FR-50, NFR-07) |
| Confirm or compensate — Enrollment | Under the activity lock, confirm activity and run together if the full cohort succeeded before cutoff. A resolved but unsuccessful cohort enters Compensating and records one obligation for each successful charge. Finish other initiated cohort workflows unless expiry intervenes. Reopen to Pending only after compensation settles before cutoff and the count is below minimum. (FR-25–26, FR-31, FR-38–39, FR-45–46, NFR-13, UC-01) |
| Cancel player enrollment — Enrollment | Under the activity lock, validate ownership, cutoff, and the initial processing gate. Record cancellation and release the place together with a refund obligation for a known success or a stop for unresolved collection. A later-discovered success creates the same owed refund. Preserve activity confirmation. (FR-21, FR-24, FR-40–42, FR-52, UC-06) |
| Expire or recover — Enrollment coordinates through existing interfaces | For due unconfirmed activities, atomically cancel and release held places, stop initial collection, and record known reversal obligations. Confirmed activities keep their confirmation and the derived window closes. Recover unsettled operations outside the transaction and apply results under the activity lock. Skip busy rows in background selection if needed and revisit them. (FR-25–26, FR-44–45, NFR-07, NFR-13) |

P7.03 uses the existing payment and run tables to apply outcomes in a fresh Activity-locked transaction. An unsuccessful cohort retains each successful attempt's provider reference and stays unsettled in Compensating. Adjustment records and compensation settlement remain part of the later lifecycle. [Outcome application](DATA_ACCESS_SETUP.md#apply-initial-confirmation-outcomes)

**Enrollment request identity.** Prefer a client-generated enrollment UUID as the record identity for one intentional join. Preserve it across network retries. Generate a fresh UUID for deliberate re-enrollment. Under the activity lock, replay a committed acceptance only if the stored player, activity, and selected method match the authenticated caller and the original request. A mismatch fails without disclosing another player's record. Return the matching record's current state even after cancellation, removal, or expiry. A rejected join consumes no identity. If the UUID primary key collides across activities, roll back and resolve the committed UUID in a fresh transaction using the same ownership and consistency checks. The HTTP binding is proposed separately in Task 1.4.1. (FR-18–21, FR-38–39, NFR-07–08)

## Provider ledger, suppression, and recovery

`sim_provider_operations` belongs to Payment Integration. Its columns are `operation_key text` PK, `kind text` (charge, refund, reversal), `amount_minor bigint`, `method_reference text` nullable, `target_charge_key text` nullable restrictive self-FK, `outcome text` (succeeded, declined, suppressed), and `decided_at timestamptz`. Checks require a method and no target for charges, a target and no method for adjustments, nonnegative amounts, and Declined or Suppressed only on charges. A partial unique target key allows at most one successful full adjustment per charge. Provider logic verifies the target's successful charge and matching amount. There are no foreign keys into the domain tables. (ADR-003, NFR-05, NFR-07, NFR-12–13)

Generate namespaced provider keys from the immutable Attempt or Adjustment UUID. A legitimate additional attempt has its own key. Delivery retries preserve the key and canonical request. The simulated effect and its definitive outcome commit together in the provider ledger before a response. An In Flight attempt may have already charged when a cancellation or expiry stops it. Resolve-or-suppress arbitrates at the provider key: if suppression wins, a delayed submission cannot charge; if a charge wins, the backend recovers that outcome and creates the owed compensation. A lookup miss alone is not a suppression guarantee.

P7.02 adds the ledger in `0005_sim_provider_ledger`. Payment derives `charge:<attempt UUID>` and the canonical payload from the prepared attempt, the stored payment amount, and the enrollment's method. Payment Integration records immutable decisions with an insert on the unique operation key. A competing insert waits for the winner, then reads that decision in a fresh Read Committed snapshot and verifies the payload. The adjustment columns and constraints reserve the approved shape for future operations. [Dispatch setup](DATA_ACCESS_SETUP.md#dispatch-an-initial-charge)

P7.04 adds `payment_adjustments` and uses the existing ledger for full refunds and reversals. The provider verifies the target's successful charge and original amount. The operation key and the unique successful adjustment for that target arbitrate concurrent delivery. Enrollment and Payment check ownership and state under the Activity lock when creating and applying reversal obligations. The provider ledger remains independent of domain records. [Compensation setup](DATA_ACCESS_SETUP.md#recover-initial-confirmation-and-settle-compensation)

| Condition | Recovery behavior |
|---|---|
| Definitive success or decline | Reuse the durable result. Only a definitive original charge decline can authorize attempt two. |
| Transient error before effect or uncertain response | Keep the original operation recoverable. A communication failure does not represent a provider decline. Replay the same key while authorized; use non-charging resolution after a stop. |
| Lost response after provider commit | Read the ledger outcome by key and apply it in a fresh domain transaction. Duplicate or stale responses never overwrite a definitive result. |
| Known non-retryable compensation failure | Park the outstanding adjustment as Needs Attention and retain a diagnostic code. After correcting the cause, resume backend recovery for the same adjustment and key. Uncertain effects stay Resolving. No support interface is introduced. |

**Dependency direction and scheduling.** Payment Integration provides `IPaymentProvider` and Payment requires it. The existing Deadline Scheduler invokes `IEnrollment` for expiry and recovery coordination. The startup recovery entry also invokes `IEnrollment`. Enrollment calls `IPayment` to prepare an operation, execute or reconcile it outside the transaction, and obtain its outcome. Enrollment then coordinates transactional result application with Payment and Activity. Payment returns outcomes to its caller and never calls Enrollment. Synchronous actions and scheduled recovery use the same domain transitions. This uses the existing component dependencies. (ADR-001, ADR-003)

One backend worker is sufficient. Wake processing after commits that create work, and scan durable queued and unsettled records at startup and periodically in bounded batches. Revisit busy items. Duplicated work across requests or workers is safe through locks, state guards, and stable provider keys. Map expected unique and exclusion conflicts using constraint identity. Roll back and retry deadlocks and serialization failures with bounded backoff in a fresh session. Resolve an uncertain commit by stable identity before retrying. Failure to apply a result never creates a new provider key.

## Verification scenarios

These are planned checks, not test results. Use PostgreSQL and the persistent simulator. See [Testing](TESTING.md).

| Scenario | Expected evidence |
|---|---|
| Last place and exact threshold | Twenty concurrent joins admit at most one for the final place. One exact-minimum run is created. Rejected requests leave enrollment records and count unchanged. (NFR-06, NFR-08) |
| Same-court publication | Of conflicting concurrent publications, only one succeeds. Adjacent intervals both succeed. An expired unconfirmed activity releases its slot even while compensation remains unsettled. (FR-11, FR-25–26) |
| Guard and commit straddle the deadline | Hold the activity lock, pass the final guard before cutoff, and commit after cutoff. A waiting expiry transaction observes the accepted transition. Repeat with a guard at equality or later, then with rollback after a passing guard. The late decision is rejected and rollback creates no eligible transition. Use cases cover join, initial confirmation, and player cancellation against their respective deadlines. (FR-24–26, FR-31, FR-44) |
| Enrollment redelivery | Matching UUID, owner, activity, and method return the same committed record, including after expiry or cancellation. Mismatches fail. A fresh eligible rejoin creates a new record. (FR-18–21, NFR-07–08) |
| Attempt and adjustment identities | Ten deliveries of one key cause at most one charge. A timeout cannot authorize attempt two. A definitive original decline authorizes exactly one additional attempt. Compensation targets each successful charge once. (FR-37–40, FR-45, NFR-07) |
| Submission races and recovery | Exercise both provider race winners, restart after provider success before domain recording, and reconcile a late success after expiry or cancellation. An unsuccessful run settles only after its successful charges are reversed. Known hard adjustment failures stay visible until recovered. (FR-24–26, FR-40, FR-45–46, NFR-13) |
