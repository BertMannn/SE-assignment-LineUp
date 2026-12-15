# Testing strategy and verification records

The [approved requirements](REQUIREMENTS.md), [architecture](ARCHITECTURE.md) and SDU exam template guide the strategy. The phase records below document execution and link to primary evidence. The [P9.01 verification record](P901_MUST_VERIFICATION.md) consolidates the Must-have results.

## Run the automated checks

The [Foundation checks workflow](../.github/workflows/foundation.yml) runs separate backend and mobile jobs on pull requests and pushes to `main`.

From the repository root in Git Bash or a POSIX shell with Docker Compose v2 and OpenSSL:

```bash
bash .github/scripts/check-backend.sh
```

The script runs pytest with warnings treated as errors and requires the PostgreSQL tests to run without skips. It creates a unique disposable Compose project, verifies the database marker, bypasses the development `.env`, and cleans up its own resources. A host pytest run that skips PostgreSQL is partial. See the [PostgreSQL test setup](DATA_ACCESS_SETUP.md#run-the-postgresql-integration-suite).

In a PowerShell terminal at the repository root with the pinned Node and npm versions:

```powershell
Set-Location mobile
$env:CI = 'true'
$env:EXPO_NO_TELEMETRY = '1'
$env:EXPO_NO_DOTENV = '1'
npm.cmd ci --engine-strict
git diff --exit-code -- package-lock.json
npm.cmd run typecheck
node node_modules/expo/bin/cli install --check
npm.cmd test
```

Check the local test summary for passes and zero failures, skips, or TODOs. CI enforces these conditions. Device HTTPS and integrated journeys use separate [manual verification](EXPO_HTTPS_VERIFICATION.md).

The latest hosted verification of the submission baseline is the [successful P9.06 merge run](https://github.com/BertMannn/SE-assignment-LineUp/actions/runs/49478891059) on `18e821e`. The [CI record](CI_CHECKS.md) preserves earlier runs and dependency findings. Phase records below describe their own historical environments and test totals.

## Test levels

- Unit: scheduling validation, enrollment eligibility, lifecycle transitions, simulated payment outcomes. Plan at least four tests on problematic parts and explain why those parts are problematic (the exam checklist says four; detailed section says three).
- PostgreSQL integration: concurrent enrollment/publication, duplicate requests, transaction rollback, payment idempotency and compensation. Do not substitute SQLite for PostgreSQL concurrency verification.
- API/functional: registration, authentication, role/venue authorization, publication, discovery, payment registration, enrollment, cancellation and status.
- Non-functional: use the fit criteria below.
- System: complete manager publication and player enrollment workflows, initial confirmation success/failure, late joins, cancellation/refunds and deadline closure.
- UI/UAT: representative player and manager workflows, clear payment conditions, English interface and usability. Record real participant evidence; do not fabricate results.

## Non-functional verification targets

| ID | Priority | Verification target |
|---|---|---|
| NFR-01 | Should | After five failed login attempts for the same account-and-source combination within ten minutes, reject further attempts from that combination for fifteen minutes. |
| NFR-02 | Should | At least 95% of 100 search/filter requests complete within two seconds with 100 activities and ten concurrent users. |
| NFR-03 | Should | At least four of five representative first-time users find and enroll in an available activity within three minutes without assistance, using prepared accounts and payment methods. |
| NFR-04 | Must | All stored passwords use salted hashing; all authentication requests use HTTPS. Inspect stored credentials and verify transport. Local HTTP alone does not satisfy this criterion. |
| NFR-05 | Must | Database and source inspection confirm no raw card numbers or CVV are stored; only provider references and non-sensitive payment metadata are retained. |
| NFR-06 | Must | Twenty simultaneous enrollment attempts compete for one remaining place: at most one succeeds and final count does not exceed capacity. |
| NFR-07 | Must | Repeat the same payment operation ten times with the same idempotency key; at most one successful charge using the simulated provider. |
| NFR-08 | Must | For every failed-enrollment test case, participant count and existing enrollment records remain unchanged. Resolve distinction between failed enrollment and accepted enrollment followed by failed payment. |
| NFR-09 | Should | Registration, authentication, payment, discovery, filtering, enrollment and cancellation pass the same scenarios on one supported Android version and one supported iOS version. |
| NFR-10 | Must | All navigation labels, form labels, validation messages and activity information field labels in defined workflows are in English. |
| NFR-11 | Must | All defined authorization cases confirm players and unauthorized managers cannot create, update or access restricted management data for another venue. |
| NFR-12 | Should | Replace one simulated provider with another test implementation without changing enrollment or confirmation logic; verify through automated integration tests. |
| NFR-13 | Must | In all defined simulated payment-failure scenarios, no activity is confirmed unless required payments succeed; all successful payments from an unsuccessful initial confirmation attempt are marked reversed. |

## Core functional scenarios (proposed test backlog)

| Scenario | Requirements | Expected outcome |
|---|---|---|
| Publish valid activity; reject invalid limits, overlaps and schedule | FR-04,09–11,47–49 | Valid publication succeeds; invalid or unauthorized requests do not create activities. |
| Discover and inspect available activities | FR-13–14,17 | Available activities and required details are returned; sport filtering works. |
| Enroll below minimum | FR-18–21,28 | Eligible enrollment recorded, count updated, no premature charge. |
| Reject invalid enrollment | FR-18–20,44,51 | Missing method, duplicate, full, expired or processing activity rejects enrollment. |
| Reach minimum and collect successfully | FR-29–31,50–52 | Enter processing, block conflicting enrollment/cancellation, confirm after required payments succeed. |
| Retry and fail initial confirmation | FR-37–39,45–46 | One additional attempt; remove failed enrollment, reopen place, reverse successful charges and return to pending when specified. |
| Join confirmed activity | FR-41,37–39 | Collect on acceptance; apply retry/removal rules if payment fails. |
| Cancel eligible paid enrollment | FR-21,24,40,42,52 | Request full refund, update count, retain confirmed status after permitted cancellation; reject ineligible cancellation. |
| Enrollment deadline | FR-25–26,44 | Close enrollment automatically; cancel without successful confirmation; preserve confirmed activity. Resolve in-flight payment behavior before testing that race. |
| View commitments and statuses | FR-23,30,32 | Player sees enrolled activities and correct confirmation/payment status. |

## Evidence and traceability

Record requirement ID, use case, test ID, setup, expected result, actual result, evidence and status. Mark not implemented/not tested explicitly. Use deterministic simulated payments, not real financial transactions. Record actual environment and workload for non-functional tests. The scenarios above are a starting backlog, not exhaustive coverage or test results.

### P5.01 availability data

| Trace | Automated evidence | Later acceptance coverage |
|---|---|---|
| FR-13, FR-17, UC-04 | PostgreSQL batch projection supplies activity-wide counts, remaining capacity and availability. Publication uses the same projection. | Discovery HTTP and mobile flows in P5.02–P5.03. |
| FR-18, FR-27 | PostgreSQL checks the selected method belongs to the player, opaque reference uniqueness, and restrictive deletion. | Simulated registration in P6.01 and authenticated enrollment guards in P6.02. |
| FR-19, FR-20, FR-21, NFR-06, ADR-002 | PostgreSQL verifies duplicate held-place rejection, including independent concurrent transactions, terminal history, capacity boundaries, count release and caller rollback. Alembic tests verify the revision, metadata and preservation of existing data. | Concurrent admission for the last place and full join transaction acceptance in later enrollment tasks. |
| FR-25, FR-44, FR-51 | Unit and PostgreSQL tests cover the inclusive cutoff, precedence, equivalent offsets and activity state preservation on reads. | Enrollment rejection at the guards in P6.02 and periodic deadline processing in P8.02. |

The focused tests are `backend/tests/integration/test_availability_data.py`, the Alembic checks in `backend/tests/integration/test_postgres.py`, and the availability cases in `backend/tests/test_publication.py`. [Local verification](CI_CHECKS.md#reproduce-the-backend-job) · [Implementation plan](IMPLEMENTATION_PLAN.md#phase-5--activity-discovery)

### P5.02 discovery contract

| Trace | Automated evidence |
|---|---|
| FR-13, FR-14, UC-04 | PostgreSQL API tests cover Available-only discovery, Pending and Confirmed activities, single sport filters, rejection of malformed and repeated filters, empty results, and ordering across courts and venues. |
| FR-17, NFR-10, UC-04 | List, detail, and publication use the public Activity schema. Tests cover UTC timestamps, integer DKK minor units, unavailable details, stale list results, and English error responses. |
| ADR-001–002 | Tests exercise the current Player role, availability precedence at the cutoff, constant query count, a coherent PostgreSQL snapshot during concurrent changes, and read-only behavior. |

Evidence comes from `backend/tests/integration/test_discovery_api.py` and `backend/tests/test_discovery.py`. P5.03 owns mobile discovery acceptance, and the later enrollment tasks own player eligibility and writes. [Discovery setup](DATA_ACCESS_SETUP.md#discover-activities) · [Implementation plan](IMPLEMENTATION_PLAN.md#phase-5--activity-discovery)

### P5.03 mobile discovery

| Trace | Automated evidence |
|---|---|
| FR-13–14, UC-04 | Tests exercise authenticated list and detail requests, sport filters, result ordering, empty lists, refresh, validation errors and safe failure messages. |
| FR-17, NFR-10, UC-04 | Presentation tests cover Copenhagen dates and repeated hours across host time zones, exact minor-unit prices, counts, capacity, and separate confirmation and enrollment availability labels. |
| FR-18, ADR-001 | State tests cover stale results, the disabled join affordance, request cancellation, foreground revalidation, sign-out, and account and role changes. The manager publication regressions remain in the mobile suite. |

`mobile/tests/discovery.test.mjs` exercises the transport with a mocked fetch, presentation functions and state transitions. Native Metro exports verify bundling. The operator verified trusted HTTPS, discovery, filtering, details, and session isolation on an iPhone. After the controlled deadline update, the on-device check refreshed an already-open detail screen. Direct navigation from a stale card remains automated coverage. Enrollment acceptance remains part of later tasks. [P5.03 iPhone observations](EXPO_HTTPS_VERIFICATION.md#p503-operator-observations-on-11-december-2026)

### P6.01 simulated payment methods

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-27, UC-10 | PostgreSQL API tests cover registration and persistence, exact envelopes and statuses, ordered owner-only lists, current Player authorization and recovery by GET after a lost POST response. A deliberate subsequent registration creates a second method. | Simulated backend registration and listing. Mobile registration and selection belong to P6.03. |
| FR-18, UC-01 | A Player can obtain their own persisted method through the public API. | Payment method prerequisite. Enrollment acceptance belongs to the later enrollment tasks. |
| NFR-05 | Unit tests check opaque reference generation. API and schema checks verify reference confinement, rejection of card and other unknown fields, and sanitized responses and logs for rejected inputs and internal failures. | Registration and listing paths. |
| ADR-003 | Tests cover the simulator's failure mapping, invocation without a domain transaction, role changes during the call, and rollback on a PostgreSQL constraint failure. | Provider substitution for registration. P7.02 covers the simulator ledger and dispatch. |

Focused evidence is in [provider unit tests](../backend/tests/test_payment_provider.py) and [PostgreSQL API tests](../backend/tests/integration/test_payment_api.py). [Registration setup](DATA_ACCESS_SETUP.md#register-and-list-simulated-payment-methods) · [Provider boundary](ARCHITECTURE.md#target-system-and-prototype)

Local verification passed 490 backend tests, including 294 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, TypeScript, online Expo compatibility check and all 75 mobile tests passed with zero skips. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P6.02 enrollment guards

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-18–21, FR-44, FR-51, UC-01 | PostgreSQL covers a committed Holding Place, the resulting count, current Player and method ownership guards, missing activity, duplicate, Full, Cancelled, and Payment Processing. Unit tests cover the exact cutoff and activity-gate precedence. A blocked PostgreSQL join crosses the cutoff before taking the activity lock. | Internal below-minimum admission and eligibility. Public enrollment and status are part of P7.05. |
| FR-28 | Pending admission below the threshold preserves activity state and makes no provider call. Threshold-reaching and Confirmed requests leave database state intact. | Below-minimum behavior and the Phase 7 boundary. Collection workflows remain a later exercise. |
| NFR-06, ADR-001–002 | Tests observe real PostgreSQL blocking for admissions around the minimum, duplicate joins, and concurrent role changes or account removal. | Concurrency for this slice. Final-place admission with collection and the twenty-request acceptance scenario belong to Phase 7. |
| NFR-07–08 | Matching UUIDs replay current and terminal records, mismatches use one conflict, and simultaneous same- or cross-activity deliveries preserve a single UUID. A post-insert failure rolls back, and a PostgreSQL serialization failure permits a bounded retry. | Enrollment request identity and rejection invariance. Payment idempotency still requires the later provider and payment workflows. |

Focused coverage is in [admission unit tests](../backend/tests/test_enrollment_admission.py) and [PostgreSQL admission tests](../backend/tests/integration/test_enrollment_admission.py). [Transaction setup](DATA_ACCESS_SETUP.md#admit-a-player-below-the-minimum)

Local verification passed 531 backend tests, including 325 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, TypeScript, online Expo compatibility check and all 75 mobile tests passed with zero skips. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P6.03 mobile method selection

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-27, UC-10, ADR-003 | The mobile tests verify authenticated GET and empty-object POST, strict response validation, method selection, duplicate submission prevention, and uncertain-response recovery by GET without replay. The host checkpoint also drops a committed response through the isolated proxy. | Simulated method registration and selection. |
| FR-18, NFR-05, NFR-10 | The app validates selection against the owned list, discards obsolete responses, and clears protected data on session expiry, sign-out, account change, and role change. The screen presents English controls and recovery messages without card fields. | Selecting a method is an enrollment prerequisite. Enrollment acceptance remains a later task. |

[Mobile tests](../mobile/tests/payment-methods.test.mjs) · [iPhone operator checkpoint](EXPO_HTTPS_VERIFICATION.md#p603-iphone-payment-methods-checkpoint)

Local verification passed 84 mobile tests and 531 backend tests, including 325 PostgreSQL cases, with zero skips. Backend warnings were treated as errors. The frozen mobile install, TypeScript, online Expo compatibility, and both iOS and Android Hermes exports passed. On 11 December 2026, the operator verified the simulated payment method flow on a physical iPhone, including trusted HTTPS, selection after refresh, recovery after response loss, registration protection when recovery failed, and Player and Venue Manager isolation. The independent database check found three methods, all owned by the original Player, and zero enrollments. This covers the method-selection prerequisite of FR-18. [Physical observations](EXPO_HTTPS_VERIFICATION.md#p603-physical-iphone-observations)

A repeat npm audit on the locked checkpoint installation reported three existing moderate package entries and zero high or critical entries. The path is `expo@58.1.2 → @expo/fingerprint@0.22.0 → minimatch@10.2.6`. The two advisories apply to `minimatch`, and npm also reports the two dependent packages. P6.03 did not change the dependency pins or lockfile. [Mobile dependency audit](CI_CHECKS.md#mobile-dependency-audit)

### P7.01 atomic confirmation cohort

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-28, FR-29–30, FR-50, UC-01 | Below-minimum admission leaves payment tables empty. Threshold admission creates one exact set of held enrollments with a Collecting run, Queued payments, and Ready original attempts. Tests cover a minimum of one, zero and large DKK minor-unit prices, method ownership, and advancing the sequence of a surviving enrollment. | Durable preparation. Dispatch and public status projection are later Phase 7 tasks. |
| FR-31, NFR-13 | The activity stays in Payment Processing. Rollback tests inject failures after the enrollment insert, activity update, and each of the three cohort inserts. Migration tests check the upgrade and downgrade round trip, earlier row preservation, lifecycle constraints, uniqueness, and restrictive foreign keys. | Atomic preparation only. Confirmation, compensation, and payment consistency across provider failures require the later workflows. |
| FR-51, NFR-06, ADR-001–002 | Independent PostgreSQL sessions verify blocking via `pg_blocking_pids` and then check the committed cohort and rejection of competing fresh joins. Matching deliveries replay and conflicting method or activity deliveries fail. The cutoff is checked at equality with a fixed decision time, and with the live database clock after a request waits past the deadline. | Threshold concurrency under the activity lock. Final-place concurrency for Confirmed late joins remains a later exercise. |
| FR-52 | The slice exposes no player cancellation path. | The processing gate for player cancellation belongs to P8.01. |

[PostgreSQL admission tests](../backend/tests/integration/test_enrollment_admission.py) · [Migration and constraint tests](../backend/tests/integration/test_confirmation_cohort_schema.py) · [Transaction setup](DATA_ACCESS_SETUP.md#prepare-initial-confirmation-at-the-threshold)

The disposable backend run passed 574 tests, including 369 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, lockfile comparison, TypeScript, and online Expo compatibility check passed. All 84 mobile tests passed with zero skips and zero TODOs. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P7.02 durable charge dispatch

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-29–30, UC-01, ADR-001–002 | An independent session observes Collecting and In Flight and can acquire the Activity lock with `NOWAIT` before provider invocation. Tests cover stored integer amounts including zero, stale or invalid attempts, deadline equality, a lock wait that crosses the deadline, and rollback during preparation. | Durable authorization and provider invocation for the original attempt. Domain status and outcomes are applied in later tasks. |
| NFR-07, ADR-002–003 | Ten identical deliveries share one committed decision. Independent PostgreSQL sessions observe blocking for duplicate requests, conflicting payloads, and both charge and suppression orderings. Fresh simulator instances replay persisted outcomes. Migration round trips preserve domain history and verify provider ledger constraints. | Provider-level charge idempotency and suppression. Adjustments and their execution remain later work. |
| FR-37, NFR-13 | Tests inject pre-effect or pre-commit failures and a response loss after provider commit. An unknown outcome preserves the original In Flight identity, and replay can recover a definitive success or decline. Stopped resolution suppresses an authorized but delayed submission or returns its committed outcome. | Unknown outcomes remain distinct from definitive declines. Additional attempts, confirmation, compensation, and end-to-end payment consistency require later workflows. |

[PostgreSQL dispatch tests](../backend/tests/integration/test_charge_dispatch.py) · [Ledger migration and concurrency tests](../backend/tests/integration/test_sim_provider_ledger.py) · [Dispatch setup](DATA_ACCESS_SETUP.md#dispatch-an-initial-charge)

The disposable backend run passed 624 tests, including 410 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, lockfile comparison, TypeScript, and online Expo compatibility check passed. The repository's mobile CI gate passed all 84 tests with zero skips and zero TODOs. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P7.03 confirmation outcomes

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-29–31, FR-50, UC-01, ADR-001–002 | Every member of the exact cohort must have a successful attempt with a provider reference. Concurrent duplicate and distinct results wait on the Activity lock and commit one confirmation. The final guard rejects confirmation at equality or after a lock wait that crosses the cutoff. | Internal outcome application and successful initial confirmation. |
| FR-37–39, FR-51, NFR-07, ADR-001–003 | An original decline durably creates one additional attempt with the same amount and method under a new key. Second decline releases one place. Other eligible members can finish, and admission remains blocked during Payment Processing. Unknown responses replay the first identity. PostgreSQL verifies rollback at the attempted state, enrollment, payment, activity, and run writes, including the additional-attempt insert. | Bounded attempts and terminal enrollment removal for initial collection. |
| FR-45, NFR-13 | Failed or expired cohorts enter Compensating. Successful charge references survive, and expired In Flight work remains recoverable through stopped resolution. Applying a late no-charge result cannot remove a held enrollment as a payment failure. | Compensation preparation. Reversal execution, settlement, and end-to-end payment consistency require later tasks. |
| FR-52 | The existing processing state remains in effect when payment failure frees a place. | Player cancellation and its processing guard belong to P8.01. |

[PostgreSQL outcome tests](../backend/tests/integration/test_confirmation_outcomes.py) · [Outcome unit tests](../backend/tests/test_confirmation_outcomes.py) · [Transaction setup](DATA_ACCESS_SETUP.md#apply-initial-confirmation-outcomes)

The disposable backend run passed 660 tests, including 441 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, lockfile comparison, TypeScript, and online Expo compatibility check passed. The repository's mobile CI gate passed all 84 tests with zero skips and zero TODOs. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P7.04 adjustments and recovery

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-30, FR-40, NFR-07, UC-06, ADR-002–003 | Migration round trips preserve the domain and provider ledger. PostgreSQL verifies restrictive history, unique adjustment per charge, exact target and amount checks, zero-cost operations, concurrent delivery arbitration, payload conflicts, and replay through a fresh provider. | Domain reversal history and provider refund and reversal capability. Player cancellation belongs to P8.01. |
| FR-45–46, NFR-13, UC-01, ADR-001–003 | Every successful charge in an unsuccessful cohort has one reversal. A run stays unsettled while a charge or reversal is unresolved. Before-cutoff settlement preserves surviving enrollments for a later cohort. Equality and later settlement keep the activity Cancelled. Rollback tests cover the initial reversal intent and the adjustment, run, and activity writes during settlement. | Initial compensation and the expiry behavior required for unfinished confirmation runs. General deadline and cancellation integration remain in Phase 8. |
| FR-30, FR-45, NFR-07, NFR-13, ADR-001–003 | Startup and periodic recovery process committed work. PostgreSQL tests cover charge or suppression winning, late success, concurrent recovery, lock-free provider invocation, and replay after a committed provider effect. An older definitive failure cannot re-park a resumed reversal. Scheduler tests cover savepoint commit and rollback and continued execution after an unexpected failure. | Durable recovery for initial charges and reversals. End-to-end consistency for the later cancellation and late-join workflows requires further verification. |

[PostgreSQL adjustment tests](../backend/tests/integration/test_payment_adjustments.py) · [Compensation and recovery tests](../backend/tests/integration/test_compensation_recovery.py) · [Recovery setup](DATA_ACCESS_SETUP.md#recover-initial-confirmation-and-settle-compensation)

The final disposable backend run passed 713 tests, including 481 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, lockfile comparison, TypeScript, and online Expo compatibility check passed. The repository's mobile CI gate passed all 84 tests with zero skips and zero TODOs. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P7.05 join and status API

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-18–22, NFR-06–08, UC-01, ADR-001–002 | Public requests cover first acceptance with Location, matching replay in changing activity and participation states, concurrent matching delivery, generic identity conflicts, role and method ownership, input validation, and all admission guards. A role change after commit preserves the accepted response and is enforced on later requests. | Admission, public idempotency, and the exact cutoff. |
| NFR-06, FR-20–21, FR-41, UC-01 | Twenty distinct eligible players with owned methods and fresh IDs wait on real PostgreSQL locks while competing through the public endpoint for one remaining Confirmed place. One receives `201`, and nineteen receive `409 ACTIVITY_FULL`. The held count ends at capacity (two). The only new enrollment, standalone workflow, and provider ledger charge belong to the winner. | Final-place capacity and persistence integrity. |
| FR-30, FR-37–39, FR-41, NFR-07–08, NFR-13, UC-01, ADR-001–003 | Commit wakes collection. The provider can acquire the Activity lock independently. Tests cover success, one additional attempt, place release after terminal decline, unknown outcomes before and after the provider commits, and collection across the enrollment cutoff. Injected failures during intent preparation and participation release test rollback and replay against the ledger. | Durable simulated late-join charging with retained Activity confirmation. |
| FR-21, FR-23, FR-30, FR-32, NFR-13, UC-07, ADR-001–002 | Own history includes terminal rows and breaks acceptance-time ties by UUID. Cross-player detail returns the same 404 as an absent record. A single status query projects multiple enrollments. Evidence covers outstanding and completed adjustments, privacy, and the latest Payment after an unsuccessful confirmation run. | Enrollment and payment status with cancellation eligibility. P8.01 implements the cancellation endpoint and refund workflow. P8.02 covers general activity expiry and deadline races. |

[Public PostgreSQL tests](../backend/tests/integration/test_enrollment_api.py) · [Status unit tests](../backend/tests/test_enrollment_status.py) · [Endpoint and transaction setup](DATA_ACCESS_SETUP.md#join-an-activity-and-read-enrollment-status)

The final disposable backend CI run passed 775 tests, including 527 PostgreSQL cases, with warnings treated as errors and zero skips. The implementation's frozen mobile install preserved the lockfile. TypeScript, online Expo compatibility, and the mobile CI gate passed, with all 84 mobile tests passing and zero skips or TODOs. [Verification commands](CI_CHECKS.md#reproduce-the-backend-job)

### P7.06 mobile join and My Games

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-18, FR-28–31, FR-41, NFR-07–08, NFR-10, UC-01, ADR-001 | The enrollment client tests exercise the authenticated request paths and response shapes. The controller tests verify eligibility, saving a UUID before the first PUT, duplicate taps, reuse across missing detail responses, stale Activity rejections, and recovery after reopening the app. | Mobile Join and owner-scoped response-loss recovery. Pending activities explain the threshold and Confirmed activities explain immediate collection. |
| FR-23, FR-30, FR-32, NFR-10, UC-07 | Tests cover loading, empty, retry and populated views, terminal records, independent status presentation, retirement of obsolete responses, foreground refresh, bounded backoff and manual refresh for Needs Attention. | My Games and enrollment detail. Player cancellation and refunds remain Phase 8 workflows. |

[Mobile enrollment tests](../mobile/tests/enrollments.test.mjs) · [Physical iPhone results](P706_DEVICE_CHECK.md#physical-iphone-results) · [Read-only PostgreSQL evidence](P706_DEVICE_CHECK.md#read-only-database-evidence-before-cleanup)

The final review passed TypeScript and all 97 tests through the unchanged mobile CI gate, with zero skips or TODOs. The additional test covers singular and plural collection notices and the immediate-collection notice for Confirmed activities. The frozen Node 22.23.5 and npm 11.17.0 installation, lockfile comparison, exact online Expo check, and both Metro exports passed during implementation. Those results carry forward for the wording-only correction.

On 12 December 2026, the operator reported nine passing iPhone checkpoints for UC-01 and UC-07. The final review independently confirmed one Table Tennis enrollment and one simulated ledger charge in the isolated database. Intermediate Processing and matching PUT redelivery remain automated evidence. Physical Android testing and the exact device and software versions remain unconfirmed. The backend baseline remains 775 tests, including 527 PostgreSQL cases. Automatic approval review blocked the prior fresh-run attempt before tests started. Fresh hosted backend CI is required before merge.

### P8.01 player cancellation and refund

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-21, FR-24, FR-52, NFR-08, UC-06, ADR-001–002 | HTTP cases check ownership, current role, Bearer authentication, request validation, unpaid cancellation, initial Payment Processing, terminal enrollments and current status on redelivery. PostgreSQL cases check equality, cutoff and role changes while waiting for the Activity lock, a timely guard followed by a late commit, and rollback of participation and refund together. | Backend cancellation and release of one held place. General expiry and expiry races remain P8.02. |
| FR-40, FR-42, NFR-07–08, UC-06, ADR-001–003 | Repeated paid cancellation preserves Confirmed below minimum, restores available capacity and creates one full refund for the exact charge. Recovery cases check wake on commit, concurrent delivery, lost responses, Needs Attention, explicit resumption and preservation of historical reversals. | Full simulated refund workflow and public status projection. Mobile cancellation and the complete HTTPS walkthrough remain P8.03. |
| FR-41, NFR-07–08, ADR-001–003 | PostgreSQL tests cover a Ready original or additional attempt being suppressed, original-key resolution of a potentially submitted charge, recovery after an unknown result, and both winners of cancellation racing a terminal decline. Successful charges found after cancellation are refunded. | Cancellation-specific FR-41 coverage builds on ordinary late-join collection in P7.05. UC-06 is verified through the backend API. |

[PostgreSQL and API tests](../backend/tests/integration/test_enrollment_cancellation.py) · [Collection stop unit tests](../backend/tests/test_cancellation.py) · [Cancellation and refund transactions](DATA_ACCESS_SETUP.md#cancel-an-enrollment-and-recover-a-refund)

The disposable backend CI script passed all 817 tests, including 565 PostgreSQL cases, with warnings treated as errors and zero skips. That run included 38 new PostgreSQL cases and four new unit cases. Compose removed the test container, PostgreSQL service, project network and test image. Mobile evidence carries forward from P7.06 with 97 passing tests on Expo SDK 58 and Expo pinned to `58.1.3`. Hosted checks are pending. [Backend verification command](CI_CHECKS.md#reproduce-the-backend-job)

The final review added three PostgreSQL cases without changing backend production code. Four focused cases passed in the same pinned Compose environment with warnings treated as errors and zero skips. They cover a full zero-value refund, two joins competing for one place released by a concurrent cancellation, and a stale failure arriving after either a refund or a reversal resumes. The backend now collects 820 tests, including 568 PostgreSQL cases. The full-suite evidence remains the 817-test run above.

### P8.02 expiry and deadline races

| Trace | Automated evidence | Coverage |
|---|---|---|
| FR-24–26, FR-44, FR-50–52, NFR-06, UC-01, UC-05–07, ADR-001–002 | Startup and periodic recovery expire due Pending activities and release their last places. Repeated passes preserve terminal history. A failed expiry rolls back while the worker progresses. The publication API can reserve a slot freed by expiry during processing, and an overlapping reservation rolls the entire publication transaction back. A Confirmed activity closes enrollment and keeps its reservation and valid payments. | Backend deadline lifecycle and court availability. |
| FR-31, FR-45–46, NFR-13, UC-01, ADR-001–003 | Expiry suppresses unsent work, preserves an unknown charge for reconciliation and reverses the successful result exactly once. Concurrent workers preserve payment-failure history. Needs Attention stays outstanding until explicit recovery under the original adjustment identity. | Backend compensation and recovery, including late success and the existing cancellation refund regression suite. |

| PostgreSQL deadline decision | Enrollment acceptance | Initial confirmation | Player cancellation |
|---|---|---|---|
| Guard before cutoff and commit after | Acceptance commits and the waiting expiry releases the place. Matching redelivery returns the historical record. | Confirmation commits. The waiting expiry preserves the Confirmed activity and its charges. | Player cancellation commits and retains its reason through expiry and redelivery. |
| Guard at equality | Fresh join rejects. | Expiry wins and the successful charge is owed a reversal. | Fresh cancellation rejects. |
| Activity lock wait past cutoff | Fresh join rejects. | Expiry wins even when the recorded provider success predates cutoff. | Fresh cancellation rejects. |
| Rollback after a timely guard | No enrollment exists when expiry runs. | No confirmation survives. Recovery reverses the recorded success. | The waiting expiry records Cancelled by Activity. |

The matrix coordinates real PostgreSQL lock waits and commits. PostgreSQL supplies the cutoff instant for equality cases and measures when a blocked transaction crosses it. Provider timestamps on either side of the cutoff do not change the business decision. P8.03 retains mobile cancellation and end-to-end HTTPS verification. [Deadline matrix tests](../backend/tests/integration/test_deadline_races.py) · [Expiry and publication tests](../backend/tests/integration/test_activity_expiry.py) · [Expiry setup](DATA_ACCESS_SETUP.md#expire-enrollment-deadlines)

The full disposable backend gate passed **840 tests**, including **588 PostgreSQL cases**, with warnings treated as errors and zero skips. That run included 20 new PostgreSQL cases and updates to existing expiry unit and recovery tests. Compose removed the temporary PostgreSQL container, network and test image. Mobile evidence carries forward from P7.06 with 97 passing tests on Expo SDK 58 and Expo pinned to `58.1.3`. Fresh hosted backend and mobile checks remain pending. [Backend verification command](CI_CHECKS.md#reproduce-the-backend-job)

The final review added two PostgreSQL cases without changing backend production code. A repeatedly failing first expiry item leaves later UUID pages reachable, and a committed publication wakes recovery to finish the reversal while the replacement activity holds the same court slot. **All 16 focused PostgreSQL cases passed**, including the 12 deadline race cases, the provider-timestamp case, both expiry paging variants and publication wake-up. The focused run used the same pinned Compose environment, treated warnings as errors and had zero skips. The backend now collects **842 tests**, including **590 PostgreSQL cases**. The full-suite evidence remains the 840-test run above.

### P8.03 mobile cancellation and core smoke

| Trace | Evidence | Status |
|---|---|---|
| FR-23–32, FR-40–42, NFR-10, UC-06–07, ADR-001–003 | Mobile tests cover server-owned eligibility, confirmation and dismissal, duplicate actions, unpaid cancellation, pending and completed refunds, outstanding and completed reversals, cutoff and processing rejections, lost-response GET recovery, same-enrollment retry, session expiration, account and role changes, and polling. | Automated mobile evidence. |
| FR-09, FR-13–14, FR-18, FR-23–32, FR-40–42, NFR-04 and NFR-10, UC-01 and UC-04–07, ADR-001–003 | The isolated host validated trusted HTTPS, deadline and terminal fixtures, role and ownership enforcement, and a withheld response followed by authoritative GET and matching cancellation replay. The physical iPhone workflow observed manager publication, initial Payment Processing, confirmation, paid and unpaid cancellation, refund resolution, deadline closure, expiry, an outstanding reversal, and account and role isolation. A read-only PostgreSQL check found one charge, one refund obligation and one refund operation for each of the host and device response-loss fixtures. | Host and iPhone checks passed within the reported scope. Table Tennis passed at UI and ledger level. The iPhone’s temporary uncertainty message and the proxy response were unobserved. Physical Android remains outstanding. |

The pinned mobile gate passed the frozen Node 22.23.5 and npm 11.17.0 install, lockfile check, TypeScript, online Expo compatibility and **111 tests** with zero skips or TODOs. Metro exported iOS and Android Hermes bundles. The frozen install reported the three existing moderate mobile audit entries. Backend production code was unchanged. The integrated backend collects **842 tests**, including **590 PostgreSQL cases**. The previous full pinned run passed **840 tests**, including **588 PostgreSQL cases**, and the final expiry review passed **16 focused PostgreSQL cases**. Fresh hosted backend and mobile CI remain required before merge. [Cancellation tests](../mobile/tests/enrollments.test.mjs) · [Device checklist and evidence](P803_DEVICE_CHECK.md)

The physical iPhone run took place on 12 December 2026 from 06:49 to 07:14 CET on an iPhone 17 with iOS 27.2 and Expo Go 58.0.8. The isolated host resources have been removed. The original development resources and public CA were verified unchanged. Removal of the isolated certificate profile and trust on the iPhone is unconfirmed. [Physical iPhone results](P803_DEVICE_CHECK.md#physical-iphone-results)

The focused final review changed documentation only. All 27 enrollment and cancellation tests passed with the pinned Node version and zero skips or TODOs. [Enrollment and cancellation tests](../mobile/tests/enrollments.test.mjs)

### P9.01 Must-have verification

The [requirement matrix](P901_MUST_VERIFICATION.md#requirement-matrix) traces all 38 Must functional and eight Must non-functional criteria to code, named cases and environments at the P8.03 merge. The focused review records 46 Pass. NFR-13 uses PostgreSQL evidence for confirmation gating, reversal of every successful charge before settlement, and explicit resumption of a parked adjustment. The Padel device run observed the parked state. [NFR-13 assessment](P901_MUST_VERIFICATION.md#nfr-13-confirmation-and-reversal-consistency) Fresh verification passed 842 backend tests including 590 PostgreSQL cases, with warnings treated as errors and zero skips. All 111 mobile tests passed with zero skips or TODOs. The locked install, TypeScript, Expo compatibility and both Metro Hermes exports passed. [Fresh verification](P901_MUST_VERIFICATION.md#fresh-verification)

The system evidence index covers the earlier Windows host HTTPS and iPhone checkpoints and retains the P8.03 Table Tennis interception and uncertainty-message gaps. Physical Android, isolated iPhone certificate removal and formal UAT remain unverified. The report mapping identifies unit, functional, non-functional, integrated system and UAT evidence. [System and device records](P901_MUST_VERIFICATION.md#system-and-physical-device-evidence) · [Exam report evidence](P901_MUST_VERIFICATION.md#evidence-available-for-the-exam-report)

### P9.02 discovery enhancements

| Trace | Evidence |
|---|---|
| FR-15–16, UC-04 | PostgreSQL API cases cover individual and combined filters, case-insensitive literal location matching, empty results, malformed and repeated parameters, and exact Copenhagen midnight boundaries with a non-Copenhagen database session. Spring and autumn cases cover the 23-hour day and both occurrences of a repeated hour on the 25-hour day. |
| FR-13–14, FR-17, ADR-001–002 | Discovery regressions exercise current Player authorization, start-time and UUID ordering, the unchanged public response, and the exclusion of Full, Closed, Cancelled and Payment Processing. The filtered query still reads the venue, schedule, held count and decision time in one PostgreSQL statement, including when a concurrent writer changes the matching venue location. |
| FR-15–16, FR-22, NFR-10, UC-04 | Mobile transport, controller and presentation cases exercise encoded query parameters, validation, applying and clearing filters, refresh with the applied filters, and delayed results after filter changes. Presentation covers Full in activity details and My Games and preserves separate confirmation and enrollment states. |
| NFR-02 | PostgreSQL applies location and date predicates before projecting availability. The date predicate compares the stored start timestamp against two bounds, and the query-count regression covers filtered and unfiltered discovery. P9.06 retains the 100-request timing criterion with 100 activities and ten concurrent users. |

P9.02 branches from the P9.01 merge at `d5dd22b`. The P9.01 Must-have matrix continues to document its original verification run. [Backend discovery cases](../backend/tests/integration/test_discovery_api.py) · [Mobile discovery cases](../mobile/tests/discovery.test.mjs)

The full pinned backend run on disposable PostgreSQL passed **860 of 861 tests**, including all **609 PostgreSQL cases**, with zero skips. The OpenAPI test initially failed because it expected the location schema to omit descriptive metadata. After correcting the test to check the parameter types and date format, the focused OpenAPI case passed in the same pinned Python test image. Both invocations treated warnings as errors.

The locked mobile install passed with Node 22.23.5 and npm 11.17.0. TypeScript and the online Expo compatibility check passed. All **114 mobile tests** passed with zero skips or TODOs. Metro produced Hermes bundles for iOS and Android. Physical-device execution and hosted CI remain pending for P9.02.

The final review aligned mobile location validation with the API's whitespace handling and added PostgreSQL coverage for Unicode whitespace, an accented location, literal wildcard characters, and significant spaces. The pinned Compose run passed all **51 focused backend tests**, including **49 PostgreSQL cases**, with warnings treated as errors. The final backend inventory is **863 tests**, including **611 PostgreSQL cases**. The final mobile inventory is **114 tests**. All **44 focused mobile tests**, TypeScript and both Hermes exports passed after the review change. These focused results supplement the original runs above.

Fresh hosted backend and mobile CI are required before merge. Physical verification remains outstanding on iOS and Android. The device walkthrough should use trusted HTTPS to apply and clear combined filters, refresh them after foregrounding, and check account isolation. Use an activity that starts near Copenhagen midnight to verify the selected date and displayed time. Fill a previously listed activity and check Full in its details and in My Games, confirm the separate confirmation and payment labels, and verify that Available discovery excludes it.

### P9.03 in-app notifications

| Trace | Evidence |
|---|---|
| FR-33–35, ADR-001–002 | Confirmation tests check the full cohort and withhold notifications before confirmation. Payment tests check the retry window, terminal failure, rollback and replay. Expiry tests check cancellation of held enrollments through the recovery worker. |
| FR-43, UC-08, ADR-002 | PostgreSQL tests cover owner-only reads, current-role authorization, response fields, restart persistence, timestamp and UUID ordering, rollback and concurrent duplicate insertion. The migration suite checks the new head, schema metadata and downgrade and re-upgrade. |
| NFR-10, UC-08 | Mobile tests cover the English event messages, Copenhagen timestamps, request validation, refresh cancellation and account isolation. |

The pinned disposable backend gate passed **865 tests**, including **613 PostgreSQL cases**, with warnings treated as errors and zero skips. The full run used the same production backend code. The explicit fresh-application lifespan assertion added afterward passed in a focused pinned PostgreSQL run. The mobile gate passed **117 tests** with zero skips, TypeScript, online Expo compatibility and both iOS and Android Hermes exports.

Final review passed **9 focused PostgreSQL cases** and **21 focused mobile cases**. The regressions cover unknown late-join outcomes, terminal failure after rollback and recovery, a second terminal failure after deliberate re-enrollment, confirmation after a failed cohort, player-initiated cancellation, migration downgrade and re-upgrade with an existing enrollment, and navigation to a cancelled activity from Notifications. Production code did not change during the review. Final inventory is **866 backend tests**, including **614 PostgreSQL cases**, and **118 mobile tests**. Fresh hosted backend and mobile CI are mandatory before merge.

### P9.04 venue monitoring

| Trace | Evidence |
|---|---|
| FR-04, NFR-11, UC-09 | API cases exercise unauthenticated and Player rejection, two Managers assigned to different venues, empty results, reassignment, role changes, and account deletion with an existing token. |
| FR-36, ADR-001–002 | The monitoring read shares the public Activity projection and held-place availability calculation. PostgreSQL cases exercise all confirmation and enrollment availability states, public fields, historical inclusion, ordering, and held-place release. A concurrent writer changes both the Manager's assignment and a held enrollment immediately after the read statement. The response retains the original scope and count, and subsequent reads see the changes. |
| FR-36, UC-09 | Mobile cases cover transport and response validation, loading and empty labels, refresh and errors, Copenhagen times, capacity and status labels, rejected stale responses, Player isolation and preservation of the publication editor. |

The pinned disposable backend gate passed all **869 tests**, including **617 PostgreSQL cases**, with warnings treated as errors and zero skips. The mobile gate passed all **121 tests**, TypeScript, online Expo compatibility, and both iOS and Android Hermes exports.

The final review passed **5 focused PostgreSQL cases** and **27 focused mobile cases**. The regressions verify exact-cutoff precedence over Full and Payment Processing, exclusion of every terminal participation state, visibility immediately after publication, and rejection of obsolete mobile responses on reassignment and sign-out. The final inventory is **870 backend tests**, including **618 PostgreSQL cases**, and **122 mobile tests**. The review updated tests and documentation.

Physical iOS and Android verification remains outstanding for the consolidated Phase 9 walkthrough. Verify monitoring from Venue over trusted HTTPS using different Manager assignments and a Player account. Check refresh after an enrollment changes, foreground revalidation and the existing publication flow. Fresh hosted backend and mobile CI are required before merge.

Physical iOS and Android verification is outstanding for the consolidated Phase 9 walkthrough. From a Player account, open Notifications, refresh after each approved event, verify that activity details open, and check that switching accounts replaces the list. Verify that a Venue Manager has no Notifications entry.

### P9.06 Should-have fit criteria

The local NFR-02 workload passed with 100 of 100 successful authenticated HTTP discovery requests within two seconds. The NFR-12 PostgreSQL test passed with an independent test provider supplied through the existing Payment constructor. NFR-03 remains Not verified pending five independent first-time participants. NFR-09 remains Partial pending the paired Android and iOS runtime walkthrough. The [verification record](P906_SHOULD_VERIFICATION.md) links the raw timings and test and contains the manual protocols and setup.
