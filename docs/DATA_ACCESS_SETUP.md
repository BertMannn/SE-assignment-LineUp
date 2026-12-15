# Data access and PostgreSQL tests

The synchronous SQLAlchemy engine uses the explicit `postgresql+psycopg` dialect and Read Committed isolation. The coordinating use case owns one session and transaction per phase. It opens them with `with sessions() as session, session.begin():` and passes the same session to collaborating modules. A successful transaction context commits, an exception rolls back, and the session context releases the connection. Create the engine once for its owning process or test scope and dispose it at shutdown. FastAPI's liveness endpoint operates independently of the engine. [Approved database design](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [SQLAlchemy transaction contexts](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)

## Run migrations explicitly

With the development database configured as `DATABASE_URL` in Compose and the local stack running, apply the migration and inspect the current revision.

```powershell
docker compose exec -T api python -m alembic -c alembic.ini upgrade head
docker compose exec -T api python -m alembic -c alembic.ini current
```

Revision `0001_identity_venue` creates identity and venue tables. Revision `0002_activity_schedule` enables `btree_gist` and creates Activity. The migration role needs permission to install `btree_gist` if it is absent. Revision `0003_availability_data` adds PaymentMethod and Enrollment. Revision `0004_confirmation_cohort` adds ConfirmationRun, Payment, and PaymentAttempt. Revision `0005_sim_provider_ledger` adds the simulator's independent operation ledger. Revision `0006_payment_adjustments` adds domain adjustment history. A repeated upgrade at head is safe. Downgrading to `0005_sim_provider_ledger` drops adjustment rows and preserves earlier domain rows and the operation ledger. Downgrading to `0004_confirmation_cohort` also drops the simulator ledger. Downgrading to `0003_availability_data` also drops cohort history in dependency order. Downgrading to `0002_activity_schedule` drops enrollments and payment methods, downgrading to `0001_identity_venue` removes activities, and downgrading to base removes identity and venue data. Run downgrade and re-upgrade checks through the disposable test suite below. Alembic shares the data access metadata and accepts a caller-supplied connection. Application startup does not run schema operations. [Alembic connection sharing](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)

## Identity and venue schema

| Table | Columns beyond the UUID primary key | Integrity |
|---|---|---|
| `venues` | `name`, `location`, optional `contact_information`, `supported_sports` | Required name and location. Supported sports are a required PostgreSQL text array with an empty default. |
| `users` | `email`, `password_hash`, `role`, optional `authorized_venue_id` | Canonical email is required and unique. Password hash and role are required. The role and assignment check permits a player with no venue or a manager with one venue. A restrictive foreign key enforces the venue reference. |
| `courts` | `venue_id`, `label`, `kind`, optional `sport_type`, optional `participant_capacity` | Required venue, label and kind. The venue foreign key restricts deletion, and `ix_courts_venue_id` supports venue lookups. Kind is `court` or `field`, and descriptive capacity must be positive when supplied. |

The approved contracts specify trimming and lowercasing emails without prescribing whitespace characters or locale. P3.01 removes leading and trailing Unicode White_Space characters, then uses PostgreSQL 18's `pg_unicode_fast` collation for Unicode lowercase on UTF-8. The reusable `normalize_email` helper and the database check evaluate the same expression. Equality and uniqueness use the deterministic `C` collation, so differently composed Unicode strings can remain distinct. The expression performs only trimming and lowercasing. The development and CI Compose files use the same PostgreSQL 18 image. Email syntax validation belongs to the registration flow. [PostgreSQL collation support](https://www.postgresql.org/docs/18/collation.html) · [Approved API contracts](API_CONTRACTS.md)

P3.01 provides the persistence, hashing and provisioning used by the P3.02 authentication endpoints and P3.03 venue selection. Mobile authentication over HTTPS is covered by P3.04. [Implementation plan](IMPLEMENTATION_PLAN.md#phase-3--authentication-and-authorization)

## Activity schedule storage

`activities` stores a UUID primary key, a required court UUID with `ON DELETE RESTRICT`, a sport slug, four `timestamptz` values for the start, end and two deadlines, positive integer participant limits, a nonnegative `bigint` price in DKK minor units, and a checked confirmation state. All fields are required. The database checks minimum ≤ maximum, start < end, and each deadline ≤ start. The composite `(sport, starts_at)` index supports future discovery. The partial `(enrollment_deadline_at)` index covers `pending` and `payment_processing` for future expiry checks. Court sport and capacity remain descriptive. The local date is derived by converting the start instant to `Europe/Copenhagen`. [Approved database design](DATABASE_DESIGN.md#integrity-and-indexes)

The named PostgreSQL GiST exclusion `ex_activities_court_schedule` prevents two `pending`, `payment_processing` or `confirmed` rows from reserving intersecting intervals on the same court. Intervals are half-open `[start, end)`, so an activity can start at the previous activity's end. A `cancelled` row releases its slot. PostgreSQL applies the exclusion on inserts and updates, including writes through independent transactions. A waiting overlapping insert fails with SQLSTATE `23P01` and the constraint name if the first writer commits. It can proceed if the first writer rolls back. [Approved lifecycle rules](STATE_MODELS.md#timing-recovery-and-scheduling-policies)

The Activity module accepts RFC 3339 Copenhagen wall times that fit the Python and PostgreSQL timestamp representation. An explicit matching offset is required. A round trip through `Europe/Copenhagen` rejects spring-gap times and wrong offsets and distinguishes both occurrences of a repeated autumn hour. Fractional seconds must be exactly representable in whole microseconds. Additional trailing zeros are accepted, while sub-microsecond precision, leap seconds, and out-of-range conversions raise validation errors. The parser returns UTC instants, and schedule validation compares those instants and allows either deadline to equal the start independently. The Linux runtime supplies system timezone data, and the pinned Windows installation supplies `tzdata` through psycopg. [Approved API conventions](API_CONTRACTS.md#conventions-and-security)

Schedule validation requires integer participant limits from 1 through 2,147,483,647, the range of positive PostgreSQL `integer` values. It accepts integer prices from 0 through 9,007,199,254,740,991 DKK minor units, the range specified by the JavaScript safe integer bound. The lowercase sport slug uses ASCII alphanumeric segments separated by single hyphens. This checks format and accepts both seeded sports (`badminton` and `football`) and other slugs in the same format. [Approved Activity API](API_CONTRACTS.md#activity-and-venue-modules)

P4.01 provides persistence and domain-validation evidence for FR-09–11, FR-47–49, UC-05 and ADR-002. [Phase 4 implementation plan](IMPLEMENTATION_PLAN.md#phase-4--activity-publication) · [Verification](CI_CHECKS.md#reproduce-the-backend-job)

## Enrollment and availability data

| Table | Columns beyond the UUID primary key | Integrity and indexes |
|---|---|---|
| `payment_methods` | `player_id` UUID, `provider_reference` text, `registered_at` timestamptz | Required fields, restrictive user FK, unique opaque provider reference, unique `(id, player_id)` candidate key, and a player lookup index. Provider references are internal. |
| `enrollments` | `activity_id`, `player_id`, and `payment_method_id` UUIDs, `participation_state` text, `accepted_at` timestamptz, optional `ended_at` timestamptz | Restrictive activity, user and payment method owner FKs. Participation state and end-time checks preserve the shape of held and terminal rows. The partial unique `(activity_id, player_id)` index applies to `holding_place` and also supports held counts. The `(player_id, accepted_at)` index supports history. |

A held enrollment has no end timestamp. A `cancelled_by_player`, `removed_for_payment_failure`, or `cancelled_by_activity` row has an end timestamp at or after acceptance. Keep each enrollment UUID as its record identity and use a new UUID for a subsequent join. Existing terminal rows can coexist with a new held row. [Database integrity and indexes](DATABASE_DESIGN.md#integrity-and-indexes)

`read_activity_availability` gets the stored activity facts and held count for a batch of activity IDs in one PostgreSQL statement. Callers explicitly flush any pending ORM changes they want that statement to see. All activities in the read share `statement_timestamp()` by default. A caller can supply a timezone-aware instant for deterministic evaluation. The Activity policy compares UTC instants and applies the order Cancelled, Closed at or after the deadline, Payment Processing, Full, Available. Pending and Confirmed activities can both be Available. Remaining capacity is the maximum minus the held count. A fixture with excess held rows reports the actual count and negative remainder, and the Full gate blocks availability when no earlier gate applies. The read can report Closed while a persisted unconfirmed activity still awaits expiry. [Activity API](API_CONTRACTS.md#activity-and-venue-modules) · [Lifecycle model](STATE_MODELS.md#enrollment-availability-and-participation)

Activity reads the facts through data access. The publication coordinator uses the same policy for its response and coordinates expiry with Enrollment. Admission acquires the activity lock before reading current counts and evaluating deadline, eligibility, and capacity. The database index guards duplicate held places. [Transaction ownership and operation boundaries](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [P5.01 evidence](TESTING.md#p501-availability-data)

## Register and list simulated payment methods

Use a Player's Bearer token and send JSON `{}` to `POST /api/v1/me/payment-methods`. A successful request returns HTTP 201 with `id`, `kind: "simulated"` and `registered_at` in the `data` envelope. `GET /api/v1/me/payment-methods` returns the authenticated Player's methods ordered by registration time and UUID. After a lost or uncertain response, list the saved methods before making a deliberate retry. Each successful POST creates a new method. [Approved Payment API](API_CONTRACTS.md#payment-module)

Payment owns registration. It reads the current role in a short session, closes that session before invoking `IPaymentProvider`, and checks the role again in a fresh write transaction. PostgreSQL holds a shared account lock through commit. The simulator issues an opaque random reference and Payment persists it in the existing `payment_methods` table. The list query selects only public fields and filters by the verified account ID. The registration request accepts zero fields and rejects card credentials and simulator controls. [Transaction ownership](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [P6.01 evidence](TESTING.md#p601-simulated-payment-methods)

## Admit a player below the minimum

`EnrollmentAdmission.join` takes the verified account ID, the activity and payment method IDs, and a client-generated enrollment UUIDv4. It is an internal use case. Its result distinguishes a new acceptance from a redelivery and carries the current participation record, including terminal history. A matching UUID resolves before the method and activity eligibility checks for a new request. An owner, activity, or method mismatch returns the same identity conflict. Use a fresh UUID for a deliberate rejoin. [Enrollment API contract](API_CONTRACTS.md#enrollment-module) · [Request identity and transaction ownership](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

Enrollment owns a Read Committed transaction. Activity takes the shared workflow lock with `FOR NO KEY UPDATE` and rereads the activity. Enrollment takes `FOR SHARE` on the current account and Payment takes `FOR KEY SHARE` on the owned method for a new join. Enrollment reads the held count and current place under the activity lock and applies the cutoff using PostgreSQL `clock_timestamp()` at the decision point. The database enforces UUID uniqueness, one held place per activity and player, and method ownership. If a simultaneous join for another activity wins the UUID, Enrollment rolls back the losing write and checks that UUID in a fresh transaction. It retries only database errors that guarantee the transaction was aborted. [State model](STATE_MODELS.md#enrollment-availability-and-participation) · [P6.02 evidence](TESTING.md#p602-enrollment-guards)

A successful below-minimum join writes one Holding Place with the decision timestamp. The activity stays Pending, and availability derives the new count from the enrollment row. [Phase 6 implementation plan](IMPLEMENTATION_PLAN.md#phase-6--payment-methods-and-enrollment)

## Prepare initial confirmation at the threshold

The threshold join flushes the new enrollment under the activity lock, reads the held enrollment IDs for that activity in UUID order, and requires exactly the configured minimum. Activity enters Payment Processing and Enrollment starts a Collecting run. Payment queues one Payment and one Ready original attempt per member in the same transaction. Each payment snapshots the activity price in integer DKK minor units, including zero, and advances the sequence for its enrollment. Each attempt keeps its UUID as the stable operation identity. The run, payments, and attempts use the database decision timestamp. [Database design](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

Enrollment commits all these writes together. Matching UUID redelivery returns the current enrollment and leaves the cohort intact. Payment Processing blocks fresh joins even when capacity remains and blocks player cancellations. [P7.01 evidence](TESTING.md#p701-atomic-confirmation-cohort) · [Initial outcomes](#apply-initial-confirmation-outcomes) · [Confirmed late joins](#join-an-activity-and-read-enrollment-status)

## Dispatch an initial charge

`EnrollmentChargeDispatch.dispatch` takes the activity and attempt UUIDs. Within Enrollment's Read Committed transaction it locks Activity with `FOR NO KEY UPDATE`, rereads the run, enrollment, payment, and attempt, and checks `clock_timestamp()` against the enrollment deadline. An eligible Queued payment and its original Ready attempt become Collecting and In Flight. The attempt records the dispatch timestamp. An authorized In Flight retry reuses that timestamp and the original attempt UUID. Payment uses the stored amount in integer DKK minor units, including zero, and the enrollment's opaque method reference. [Transaction ownership](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

Enrollment commits and closes its session before calling Payment. Payment Integration opens an independent transaction to record or recover the decision. An authorized delivery retry can submit under the same attempt key. For an In Flight attempt after a stop or expiry, `resolve_stopped` can only recover the existing outcome or record suppression. A communication failure raises an unknown-outcome error and leaves the same attempt recoverable. The simulator defaults to success for new charges and supports an internal decision callback for decline scenarios. The dispatcher returns the provider result to its caller. [Provider ledger design](DATABASE_DESIGN.md#provider-ledger-suppression-and-recovery) · [P7.02 evidence](TESTING.md#p702-durable-charge-dispatch)

## Apply initial confirmation outcomes

`EnrollmentConfirmation.collect` dispatches a cohort member's attempt and applies the definitive result in a fresh Activity-locked transaction. Success records the exact provider charge reference. The simulator returns its immutable ledger key as that reference. An identical result can be applied again without changing history. Identity, state, and reference conflicts fail the application. An uncertain provider response leaves the attempt In Flight for replay. [Transaction ownership](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

An eligible original decline commits one Ready attempt numbered 2 under a new UUID. Collection immediately dispatches that attempt in a separate phase after rechecking authorization and the original decline. The payment and method stay the same. A definitive second decline during active collection marks the payment Failed and releases the enrollment once. The run stays Collecting while other eligible members finish. [Approved lifecycle](STATE_MODELS.md#payment-collection-and-adjustments)

Outcome application rereads the exact cohort under the lock and uses the PostgreSQL clock for the confirmation decision. A fully paid, held cohort before cutoff moves the activity and run to Confirmed and Succeeded together. A resolved cohort with a terminal payment failure enters Compensating. At or after cutoff, application records the provider result and runs expiry in the same transaction. Successful references and unresolved work remain available for reversal and recovery. [P7.03 evidence](TESTING.md#p703-confirmation-outcomes) · [P8.02 evidence](TESTING.md#p802-expiry-and-deadline-races)

## Recover initial confirmation and settle compensation

Enrollment creates one Requested reversal for each known successful attempt when a run enters Compensating. A late successful result records its original charge reference and any missing reversal in the same Activity-locked transaction. Before calling the provider, Enrollment and Payment commit Resolving. The provider uses `reversal:<adjustment UUID>` and the original charge amount. It records the simulated effect and result together, so replay after interruption returns the prior decision. Result application uses a fresh Activity-locked transaction. A successful adjustment changes its own state and preserves the successful Payment and attempt history. Player cancellation uses the same adjustment lifecycle with its own refund identity. [Provider ledger design](DATABASE_DESIGN.md#provider-ledger-suppression-and-recovery)

Temporary or uncertain adjustment failures remain Resolving. Definitive failures store a sanitized Needs Attention code and leave the obligation outstanding. The worker excludes parked adjustments. After correcting the cause, the internal compensation operation can resume the same identity with `reverse(activity_id, adjustment_id, resume=True)`. PostgreSQL's row version fences off definitive failures from older preparations. A successful provider effect can still be recovered if its response was lost.

The backend runs one recovery pass during startup and repeats every 30 seconds or when the outer runtime transaction commits new work. Rolling back a savepoint or its outer transaction discards the associated wake request. Each pass scans up to 16 items per queue for expiry, initial runs, charge attempts, reversals and refunds, using separate transactions for individual work. Cursors advance past failed items and wrap at the end of each scan. Scan or operation failures are logged without exposing provider payloads. An unexpected pass failure leaves periodic recovery running. Recovery sessions have no wake listener and limit PostgreSQL lock waits to two seconds and statements to ten seconds. Shutdown stops the periodic task before disposing the database engine.

An expired initial run stops admitting charge work, frees the court, and releases its remaining held enrollments. Recovery suppresses unsent Ready attempts and uses non-charging resolution for In Flight attempts. Final settlement requires every attempt resolved and each successful charge reversed. Activity can reopen before cutoff only below the minimum, preserving the surviving enrollments and all prior payment history. At or after cutoff it stays Cancelled. [P7.04 evidence](TESTING.md#p704-adjustments-and-recovery)

## Join an activity and read enrollment status

The Enrollment API requires a verified Bearer token and the current Player role. `PUT /api/v1/activities/{activity_id}/enrollments/{enrollment_id}` accepts an owned `payment_method_id` and uses the client-generated enrollment UUIDv4 as the request identity. A committed acceptance returns `201` with the enrollment detail URL in `Location`. Matching redelivery returns `200` with the current representation. Enrollment builds both responses inside the transaction that authorizes the operation. Later requests check the account's role again. Owner, activity, and method mismatches use the same conflict response. The two `GET /api/v1/me/enrollments` routes scope reads to the authenticated player. History includes terminal records and sorts by acceptance time descending, then UUID ascending. [Approved Enrollment contract](API_CONTRACTS.md#enrollment-module)

A Confirmed late join commits its held enrollment, standalone Payment, and original Ready attempt together. The Payment stores the accepted price and the enrollment records the selected method. The outer commit wakes the recovery worker, which continues across full charge pages. The dispatcher rechecks authorization under the Activity lock and commits In Flight before invoking the simulator. The established attempt identity survives unknown outcomes. An original definitive decline authorizes one additional attempt, and a definitive additional decline releases only that enrollment's place. The activity stays Confirmed. Collection for an accepted late join can continue after the enrollment cutoff. [Lifecycle](STATE_MODELS.md#payment-collection-and-adjustments)

A single PostgreSQL statement projects the owned enrollments, shared Activity availability, latest Payment by sequence, and adjustment of the successful charge. It exposes outstanding adjustments as Processing, including Needs Attention. Reversed and Refunded require a successful adjustment. Cancellation eligibility uses the same statement time. A held Pending enrollment needs a still-open enrollment window and cancellation window. A held Confirmed enrollment needs a still-open cancellation window, including during late-join collection. P8.01 implements player cancellation and refunds. P8.02 integrates general deadline transitions. [P7.05 evidence](TESTING.md#p705-join-and-status-api)

## Cancel an enrollment and recover a refund

`POST /api/v1/me/enrollments/{enrollment_id}/cancellation` takes `{}` and returns the current Enrollment. The handler verifies the Bearer token. Enrollment identifies the owner's Activity, locks it, and rereads the account and participation. A matching replay of an accepted player cancellation returns the latest status even after the cutoff. The final guard uses PostgreSQL `clock_timestamp()`. A held Pending enrollment beyond its enrollment deadline follows the existing eligibility projection and returns `ENROLLMENT_NOT_CANCELLABLE` while general expiry is pending. A Confirmed enrollment can still be cancelled after enrollment closes if its cancellation window is open. [API contract](API_CONTRACTS.md#enrollment-module) · [State models](STATE_MODELS.md#enrollment-availability-and-participation)

The cancellation transaction sets the terminal participation state and end time and records refund or collection-stop work. Activity projections count held rows, so release immediately updates participant count and available capacity. Accepted cancellation preserves Confirmed status and all payment history, including reversals from earlier confirmation runs.

Ready late-join attempts become Suppressed within the transaction. An In Flight attempt stays recoverable under its original charge key. After commit, the worker uses resolve-or-suppress so the provider can recover a definitive result or guarantee that the operation cannot charge. A late success and its full refund obligation commit together under the same Activity lock. A late decline or suppression settles the stopped payment and preserves the existing cancellation reason and timestamp.

The existing recovery worker delivers each refund under `refund:<adjustment UUID>` for the successful attempt's charge reference and stored amount. It commits Resolving before invoking the simulator and applies the outcome in a fresh Activity-locked transaction. Unknown responses remain recoverable with the same key. A definitive failure leaves the refund outstanding as Needs Attention, and backend recovery can explicitly resume the same identity once the cause is corrected. [P8.01 evidence](TESTING.md#p801-player-cancellation-and-refund)

## Publish an activity

`POST /api/v1/activities` requires a venue manager's Bearer token and exactly nine fields. Send `court_id`, `sport`, `starts_at`, `ends_at`, `enrollment_deadline_at`, `cancellation_deadline_at`, `minimum_participants`, `maximum_participants` and `price_minor`. Successful requests return HTTP 201 and the public Activity in the `data` envelope. The server generates the UUID, serializes UTC timestamps and returns Pending confirmation, zero participants, and remaining capacity equal to the maximum. A valid submission at or after its enrollment deadline still creates a Pending activity, with Closed availability derived from the database clock. [Approved Activity API](API_CONTRACTS.md#activity-and-venue-modules)

The publication coordinator owns a request-local Read Committed transaction. A read-only authorization check lets requests that already lack venue authority return without waiting for row locks. Activity then takes `FOR NO KEY UPDATE` on the court as the first row lock. Venue takes `FOR SHARE` on the current account and rereads its role, venue and court, holding the account lock through commit. This prevents a concurrent role change, reassignment or deletion from invalidating the decision while allowing the same manager to publish on different courts in parallel. An absent court and an out-of-venue court both return `404 COURT_NOT_FOUND`. Activity finds overlapping candidate UUIDs, locks the affected rows in UUID order with `FOR NO KEY UPDATE`, and rereads the schedule and state after locking. [Transaction ownership and operation boundaries](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

Enrollment checks a fresh PostgreSQL `clock_timestamp()` under the activity lock. A relevant Pending or Payment Processing activity whose enrollment deadline has been reached is cancelled, preserving the row and releasing the slot. Confirmed activities keep their reservation. Activity inserts the new Pending row in the same transaction, so an insertion or commit failure also rolls back the expiry changes when PostgreSQL aborts the transaction. Only SQLSTATE `23P01` on `ex_activities_court_schedule` maps to `409 COURT_TIME_CONFLICT`. Deadlocks and serialization failures receive up to two retries with backoff and fresh sessions. An uncertain commit returns a sanitized error and is never replayed automatically. [Approved lifecycle rules](STATE_MODELS.md#timing-recovery-and-scheduling-policies)

P4.02 provides backend evidence for FR-04, FR-09–11, FR-25–26, FR-47–49, NFR-11, UC-05, ADR-001 and ADR-002. P4.03 supplies the mobile publication workflow. P8.02 extends the same court-first publication transaction to release held places, stop initial collection and record compensation. [Implementation plan](IMPLEMENTATION_PLAN.md#phase-4--activity-publication) · [P8.02 evidence](TESTING.md#p802-expiry-and-deadline-races)

## Expire enrollment deadlines

The existing recovery worker checks due unconfirmed Activities at startup, on commit wake-ups and every 30 seconds by default. It scans expiry candidates in UUID pages of up to 16. Each candidate gets a separate transaction that locks the Activity and rereads its current state and PostgreSQL `clock_timestamp()`. A failed item stays eligible for a later pass while the worker advances to other items. The same transition runs during publication after it locks the Court and affected Activities in UUID order. Publication commits the expiry effects and new reservation together and wakes recovery after commit when it records payment work.

At or after the enrollment deadline, Pending and Payment Processing become Cancelled. Their held enrollments become Cancelled by Activity. Existing terminal reasons and timestamps survive. Older Cancelled records that still hold places are completed by the same pass. Confirmed activities keep their reservation and held places. The read model projects their enrollment window as Closed at cutoff, including while accepted late-join payments continue.

Expiry abandons an unfinished initial run, suppresses unsent attempts, preserves In Flight identities for non-charging reconciliation and requests full reversals of known successful charges. A provider result arriving at or after cutoff can record its outcome and create a reversal in the expiry transaction. Uncertain outcomes and Needs Attention reversals leave the run unsettled while the court is already free. Recovery applies results in fresh Activity-locked transactions. [Transaction and clock rules](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [P8.02 evidence](TESTING.md#p802-expiry-and-deadline-races)

## Discover activities

`GET /api/v1/activities` and `GET /api/v1/activities/{activity_id}` require a Bearer token and a current Player account. The list returns Available activities in start time and UUID order. An optional `sport` must be a single nonempty lowercase sport slug. A valid unmatched filter returns `{"data":[]}`. The detail endpoint returns the same Activity fields as the list and publication, including UTC timestamps and integer DKK minor units. It includes all availability states so a stale list result can still open. An unknown canonical UUID returns `404 ACTIVITY_NOT_FOUND`. Repeated or malformed filters and malformed activity UUIDs return `422 VALIDATION_ERROR`. [Approved Activity API](API_CONTRACTS.md#activity-and-venue-modules)

Each discovery read retrieves the activity, public venue and court fields, and held count in one PostgreSQL statement using a shared `statement_timestamp()`. The Activity module uses the same policy as publication. It evaluates activity-wide availability for the list and detail while lifecycle processing and enrollment eligibility remain separate operations. [Database design](DATABASE_DESIGN.md#integrity-and-indexes) · [P5.02 evidence](TESTING.md#p502-discovery-contract)

## Provision demonstration data

After upgrading a local development database, run the command in an interactive terminal. The Compose API service must use `APP_ENV=development` and a development `DATABASE_URL`.

```powershell
docker compose exec api python -m app.provision_demo
```

On a host with the backend dependencies installed, run `python -m app.provision_demo` from `backend/` with the same environment variables. In `APP_ENV=test`, the command instead requires an already-migrated `TEST_DATABASE_URL` and the matching `LINEUP_TEST_DB_TOKEN`. It uses the same database authorization guard as pytest. The integration suite sets up this target and exercises the command with generated passwords.

Enter a locally chosen password for each of `manager.harbor@example.test` and `manager.meadow@example.test` at the hidden prompts. Use 15–128 Unicode characters, with spaces preserved. A missing or invalid password aborts the run. The command accepts no arguments and aborts if the terminal cannot hide input. It runs only when invoked explicitly.

The demo contains Harbor Sports Hall and its badminton court, and Meadow Sports Ground and its football field. The command derives fixed UUIDs from a demo namespace, facility slugs and entity names. One transaction creates missing records and serializes repeated runs. At a reserved UUID, an existing venue must match the seed name and location, and an existing court must match the seed venue, label and kind. Existing contact details, sports and descriptive capacity are preserved. An existing manager must match the seed UUID, email, role and venue. The command reports how many managers it created. New valid passwords supplied for existing matching managers are ignored, even when they differ from the original credentials. Identity or assignment conflicts abort the whole transaction.

The Authentication Module uses `argon2-cffi==25.1.0`, a maintained Python 3.12-compatible Argon2 wrapper with binary bindings. The explicit Argon2id parameters are 19,456 KiB (19 MiB), two iterations and one lane, with a random 16-byte salt per hash and a 32-byte output. These parameters meet OWASP's minimum Argon2id profile while limiting memory per hash in local development and CI. The runtime manifest pins the wrapper and the shared constraints pin its transitive dependencies. [Argon2 implementation](https://pypi.org/project/argon2-cffi/25.1.0/) · [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

## Configure and test authentication

The API container requires `DATABASE_URL`, `JWT_SIGNING_SECRET`, `JWT_ISSUER` and `JWT_AUDIENCE` for authentication. Use a distinct random signing key for each environment. From the repository root in PowerShell, generate a local key without printing it, set the issuer and audience, and recreate the API container. Keep the key server-side. To reuse it across container recreations, store it in the ignored root `.env` or provide it through the API process environment.

```powershell
$env:JWT_SIGNING_SECRET = python -c "import secrets; print(secrets.token_hex(32))"
$env:JWT_ISSUER = 'lineup'
$env:JWT_AUDIENCE = 'lineup-mobile'
docker compose up -d --build api
```

The key is 32 random bytes encoded as 64 hexadecimal characters. Missing or invalid authentication settings return `503 TEMPORARILY_UNAVAILABLE` for otherwise valid registration and login requests and when a Bearer credential requires verification. A missing or malformed authorization header still returns its `401` Bearer challenge. The unversioned `GET /health` remains database-independent and returns `{"status":"ok"}`. The container disables Uvicorn access logging to avoid recording credentials accidentally sent in request URLs.

| Endpoint | Behavior |
|---|---|
| `POST /api/v1/auth/register` | Accepts `email` and a 15–128 character password. Returns `201` with the public player account. The transaction inserts the player against the canonical email constraint and returns `409 EMAIL_ALREADY_REGISTERED` on an email collision. |
| `POST /api/v1/auth/login` | Accepts `email` and a 1–128 character password for either role. Returns the signed JWT session and `Cache-Control: no-store`. Unknown accounts and incorrect passwords receive the same `401 INVALID_CREDENTIALS`. |
| `GET /api/v1/me` | Returns the public account, including its current role and venue assignment from PostgreSQL. Missing or invalid Bearer credentials receive a `401` with a Bearer challenge. |

Versioned routes use the approved `data` and `error` envelopes. The shared route handler returns fixed English messages and uses declared input names for any validation field details. Registration validates mailbox syntax without DNS checks and accepts the reserved `.test` domain for demonstration accounts. It uses only the canonical email produced by PostgreSQL for identity. Login uses that same PostgreSQL helper, so credential lookup works for previously provisioned addresses. Passwords are verified with their original characters. Verification accepts the LineUp Argon2id profile described above. A randomly generated in-memory dummy hash supplies bounded verification for missing, malformed or unsupported credential records.

PyJWT `2.15.1` uses HS256 with the server-only key for issuance and verification in this single backend. The token carries only `sub` (canonical account UUID), `iss`, `aud` and `exp`. The verifier pins the algorithm, requires the claims, and checks their types. It compares the integer expiry in UTC seconds against the same clock used for issuance and rejects tokens at or after expiry. The original lifetime is 60 minutes. The account must still exist on each protected request, and the token otherwise remains valid until its original expiry under the configured key. [PyJWT API reference](https://pyjwt.readthedocs.io/en/latest/api.html)

Run `bash .github/scripts/check-backend.sh` for isolated HTTP contract tests using generated keys and a verified disposable database. Use certificate-validated HTTPS and disposable credentials for any live local authentication test. P3.02 supplies backend evidence for FR-01, FR-03, NFR-04, NFR-10, UC-02–03 and ADR-001–002. Physical-device authentication over trusted HTTPS remains part of P3.04. [Local HTTPS setup](LOCAL_HTTPS.md) · [API contracts](API_CONTRACTS.md) · [CI checks](CI_CHECKS.md)

## Role and venue authorization

`GET /api/v1/me/venue` requires a venue manager's Bearer token and accepts no venue selector. HTTP 200 returns the `data` envelope with a `venue` object containing `id`, `name` and `location`, a `supported_sports` array, and a `courts` array of `id`, `label` and `kind` objects. Court order is by label, then UUID. A venue's sports and courts can each be an empty array. Sports and facility capacity remain descriptive. [Approved API contracts](API_CONTRACTS.md)

The reusable `require_player` and `require_venue_manager` API dependencies check the current PostgreSQL account after Bearer authentication. Venue selection reuses that token verification and evaluates the account role, current venue assignment and court list in one database statement. A player receives `403 ROLE_FORBIDDEN`, and a manager without a valid assignment receives `403 VENUE_ACCESS_DENIED`. Missing credentials or an invalid token retain the authentication challenges. A deleted account receives `401 INVALID_TOKEN`. Database outages return `503 TEMPORARILY_UNAVAILABLE`.

The start of the venue query is the authorization decision point under PostgreSQL Read Committed. The query needs no locks for the read-only response. A concurrent change committed after that snapshot can be reflected on the next request, including requests using a token issued before the change. Role and venue claims in a token cannot change the database decision.

The internal `resolve_authorized_court` accepts a verified account ID, requested court ID and the caller's SQLAlchemy session. Its query constrains the court ID by the manager's current venue. An absent court and another venue's court produce the same `COURT_NOT_FOUND` outcome. The helper leaves transaction ownership and row locking to its caller. In publication it serves as the initial read, followed by a fresh authority check under the court and account locks. Read Committed gives each statement its own snapshot, so the protected decision uses the locked recheck. [Transaction ownership and publication lock order](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries)

The disposable PostgreSQL tests exercise both seeded managers, cross-venue denial, shared venue access and role and assignment changes using previously issued tokens. The work provides evidence for FR-04, FR-09, NFR-11, UC-05 and ADR-001. [Phase 3 implementation plan](IMPLEMENTATION_PLAN.md#phase-3--authentication-and-authorization) · [Publication authorization](#publish-an-activity)

## Run the PostgreSQL integration suite

Use the standalone test Compose file from the repository root in PowerShell. Generate a fresh test password and a separate authorization token for each run. The temporary PostgreSQL 18 cluster runs on an internal network and stores its files in tmpfs. The test image installs the pinned test dependencies in a dedicated build target. The regular API image uses the runtime target.

```powershell
$lineupProject = "lineup-test-$([guid]::NewGuid().ToString('N').Substring(0, 12))"
$env:LINEUP_TEST_DB_PASSWORD = [guid]::NewGuid().ToString('N')
$env:LINEUP_TEST_DB_TOKEN = [guid]::NewGuid().ToString('N')
try {
    docker compose -f compose.test.yaml -p $lineupProject config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Test Compose configuration failed' }
    docker compose -f compose.test.yaml -p $lineupProject run --build --rm tests
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL test suite failed' }
} finally {
    docker compose -f compose.test.yaml -p $lineupProject down
    Remove-Item Env:LINEUP_TEST_DB_PASSWORD, Env:LINEUP_TEST_DB_TOKEN
}
```

The PostgreSQL image writes the run-specific marker as a database comment during fresh cluster initialization. The fixture requires an explicit `TEST_DATABASE_URL` and checks the matched marker and major version on every acquired connection. If `DATABASE_URL` is also present, the fixture reads the marker from the database it reaches and rejects matching or unverifiable targets. These checks cover aliases to the same database. The test password is separate from the marker. [PostgreSQL database comments](https://www.postgresql.org/docs/18/sql-comment.html)

Probe tables and migration tests use verified connections. The migration tests cover fresh and repeated upgrades, downgrade to the identity revision and base, re-upgrades, caller-owned rollback, and preservation of identity records and a preinstalled extension. The suite runs Alembic's metadata check and exercises PostgreSQL constraints directly. The concurrency test confirms that the overlapping insert waits for another connection's uncommitted reservation. It checks rejection by constraint name after a commit and successful insertion after a rollback. The suite checks `pg_available_extensions` for `btree_gist`, which the Activity migration installs when needed. Running pytest without `--postgres` skips the PostgreSQL cases. CI uses this test stack with a unique project name, password and token, project-scoped cleanup, and a check for unexpected PostgreSQL skips. [CI checks](CI_CHECKS.md) · [PostgreSQL extension catalog](https://www.postgresql.org/docs/18/view-pg-available-extensions.html)
## In-app notification storage

Alembic revision `0007_notifications` adds notification history on top of `0006_payment_adjustments`. It starts with an empty list for existing enrollments. Downgrading the revision drops notification history and leaves the enrollment and payment schema intact.

Enrollment records notifications in its existing locked transaction when the confirmation cohort succeeds, when expiry cancels an activity with enrolled place holders, or when terminal collection failure removes an enrollment. The event identity is the enrollment UUID and event type. PostgreSQL ignores a repeated insert for that identity. A failed transaction rolls back its notification writes together with the domain changes. The notification table stores no provider data and uses the existing enrollment's player and activity IDs for authorization and context.

A successful late join to an already Confirmed activity leaves the activity state unchanged. A terminal late-join payment failure still produces its own notification. Player-initiated cancellation, declined attempts that still have a retry, unknown outcomes, and reversals or refunds produce no new notification category. The enrollment player index and the unique enrollment/event index support owned lookup.

The authenticated player list orders by UTC creation time descending and UUID ascending. Players open the screen from Account and can use existing activity details for context. Reopening or refreshing the screen fetches the latest list. FR-33–35, FR-43, NFR-10, UC-08, ADR-001–002.
