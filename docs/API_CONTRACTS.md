# LineUp REST API contracts

Approved Task 1.4.1 design and refinements. [Requirements](REQUIREMENTS.md) and [Architecture](ARCHITECTURE.md) govern scope and dependencies. See [State models](STATE_MODELS.md) and [Database design](DATABASE_DESIGN.md) for backend lifecycle and transaction rules. The Must-have contract runs under `/api/v1`. Optional contracts are listed separately.

## Conventions and security

- Use plural resource names, `snake_case` fields, canonical UUID strings, and RFC 3339 timestamps. Emit timestamps in UTC. Publication accepts Copenhagen wall times with the matching explicit offset, including explicit disambiguation of repeated times. Reject nonexistent wall times. DKK amounts are nonnegative JSON integers in minor units, bounded by the JavaScript safe integer range. `5000` is DKK 50.00.
- Success uses `{"data": ...}` with an object or array. Errors use `{"error":{"code":"...","message":"...","fields":{...}}}`. The optional fields map uses input field names and English validation messages. Reject unknown input fields. Lists are deterministically ordered, unpaginated, and use an empty array for no matches.
- Authentication uses HTTPS and a signed 60-minute JWT bearer access token verified by signature, configured algorithm, issuer, audience, and expiry. Load the account's current role and venue assignment from the database for authorization. Store the token in Expo SecureStore. Logout deletes the device copy; issued tokens expire on their original schedule. There is no refresh-token store. Store only salted Argon2id password hashes. For new players, require 15–128 characters with no mandatory character classes. (FR-01, FR-03–04, NFR-04, NFR-11, UC-02–03)
- Use certificate-validated HTTPS from the actual Expo environment, including for local authentication. Host-only HTTPS and in-process API tests alone cannot establish mobile transport compliance. See Phase 2 of the [implementation backlog](IMPLEMENTATION_PLAN.md). Never expose real card data, provider keys, charge attempts, scheduler actions, or confirmation-run mutations through client routes. (NFR-04–05, ADR-003)
- Common errors where applicable are `400 MALFORMED_JSON`, `401 AUTH_REQUIRED` or `INVALID_TOKEN` with a Bearer challenge for protected routes, `403 ROLE_FORBIDDEN`, `422 VALIDATION_ERROR`, `500 INTERNAL_ERROR`, and `503 TEMPORARILY_UNAVAILABLE`. Private records outside caller scope produce the same 404 as absent records. Never include a password, token, provider detail, database error, or internal exception in an error response. (NFR-04–05, NFR-10–11)

## Shared response types

All fields are present unless marked nullable. Types below describe the contents of `data`.

| Type | Fields |
|---|---|
| Account | `id: UUID`, `email: string`, `role: player or venue_manager`, `authorized_venue_id: UUID or null`. |
| Session | `access_token: string`, `token_type: "Bearer"`, `expires_in: integer` in seconds, `account: Account`. |
| Venue | `id: UUID`, `name: string`, `location: string`. |
| Court | `id: UUID`, `label: string`, `kind: court or field`. |
| VenueSelection | `venue: Venue`, `supported_sports: string[]`, `courts: Court[]`. Sports here are descriptive seed data. |
| Activity | `id: UUID`, `sport: string`, `venue: Venue`, `court: Court`, `starts_at`, `ends_at`, `enrollment_deadline_at`, `cancellation_deadline_at` as timestamps, `minimum_participants`, `maximum_participants`, `participant_count`, `remaining_capacity`, `price_minor` as integers, `currency: "DKK"`, `confirmation_status: pending, payment_processing, confirmed, or cancelled`, `enrollment_availability: available, payment_processing, full, closed, or cancelled`. |
| PaymentMethod | `id: UUID`, `kind: "simulated"`, `registered_at: timestamp`. |
| Enrollment | `id: UUID`, `activity: Activity`, `payment_method_id: UUID`, `accepted_at: timestamp`, `ended_at: timestamp or null`, `participation_status: holding_place, cancelled_by_player, removed_for_payment_failure, or cancelled_by_activity`, `cancellation_allowed: boolean`, `payment: PaymentStatus`. |
| PaymentStatus | `status: pending, processing, successful, failed, reversed, or refunded`; `adjustment` is null or an object with `kind: refund or reversal` and `status: requested, resolving, succeeded, or needs_attention`. |

Derive activity availability in priority order: Cancelled, enrollment deadline closed, initial Payment Processing, Full, Available. Counts, remaining capacity, availability, confirmation, cancellation eligibility, and payment outcomes are server-controlled. Availability is activity-wide, and the join still checks player eligibility under the activity lock. An outstanding adjustment keeps payment status Processing and may expose Needs Attention without provider diagnostics. (FR-13, FR-17–26, FR-30–32, FR-40–42, FR-44, FR-51–52)

## Must-have endpoints

Paths are relative to `/api/v1`. GETs have no body. A dash means no endpoint-specific input. Protected-route and validation errors from the common contract apply in addition to the errors listed here.

### Authentication Module

| Method and path | Purpose, authorization, and input | Success and endpoint-specific errors | Traceability |
|---|---|---|---|
| `POST /auth/register` | Public. Body `{email: string, password: string}`. Check email syntax, trim and lowercase email, and enforce the new-player password bounds. Assign the player role on the server. | `201 Account`; `409 EMAIL_ALREADY_REGISTERED`. | FR-01, NFR-04, UC-02 |
| `POST /auth/login` | Public. Body `{email: string, password: string}`. Normalize email, require nonempty bounded password input, verify credentials for either role. | `200 Session`, `Cache-Control: no-store`; `401 INVALID_CREDENTIALS` for unknown account or wrong password. | FR-03, NFR-04, UC-03 |
| `GET /me` | Either authenticated role. Verify the stored session and return current account. Input —. | `200 Account`. | FR-03–04, NFR-04, NFR-11, UC-03 |

### Activity and Venue modules

| Method and path | Purpose, authorization, and input | Success and endpoint-specific errors | Traceability |
|---|---|---|---|
| `GET /activities` | Player. Discover published activities with availability **Available**. Optional `sport`, `location` and `date` query filters combine with AND. Sort by start then UUID. | `200 Activity[]` including an empty list for valid unmatched filters. Malformed, repeated or unknown query parameters return `422 VALIDATION_ERROR`. | FR-13–17, NFR-02, NFR-10, UC-04, ADR-001–002 |
| `GET /activities/{activity_id}` | Player. View a published activity by UUID even if it is no longer available. | `200 Activity`; `404 ACTIVITY_NOT_FOUND`. | FR-13, FR-17, FR-22, FR-25–26, UC-04 |
| `GET /me/venue` | Venue Module. Manager only. Resolve the seeded assignment and return its courts, sorted by label then UUID. Input —. | `200 VenueSelection`; `403 VENUE_ACCESS_DENIED` for invalid assignment. | FR-04, FR-09, NFR-11, UC-05 |
| `GET /me/venue/activities` | Manager only. Resolve the current database assignment and list all activities at that venue, including unavailable and historical activities. No inputs. Sort by start then UUID. | `200 Activity[]` including an empty list for a venue with no activities. Common auth errors and `403 VENUE_ACCESS_DENIED` for invalid assignment. | FR-04, FR-36, NFR-11, UC-09, ADR-001–002 |
| `POST /activities` | Activity publication through the coordinating use case. Manager only. Body `court_id: UUID`, `sport: string` slug, all four Activity timestamps, `minimum_participants: integer`, `maximum_participants: integer`, `price_minor: integer`. Require authorized court, positive min and max with min ≤ max, end after start, both deadlines at or before start, and valid amount. | `201 Activity` in Pending; `403 VENUE_ACCESS_DENIED` for invalid assignment; `404 COURT_NOT_FOUND` for absent or out-of-venue court; `409 COURT_TIME_CONFLICT`; invalid parameters → `422 VALIDATION_ERROR`. | FR-04, FR-09–11, FR-47–49, NFR-11, UC-05, ADR-002 |

Each filter may appear once. Omit unused filters.

| Filter | Accepted value |
|---|---|
| `sport` | A normalized lowercase sport slug such as `table-tennis`. |
| `location` | A nonblank string without null characters, matched as a case-insensitive literal substring of the venue's location. Spaces in the value are significant. Characters such as `%` and `_` match literally. |
| `date` | A valid calendar date in exact `YYYY-MM-DD` format. Match the activity's start from local midnight inclusive to the next local midnight exclusive in Europe/Copenhagen. DST transition days can span 23 or 25 hours. |

Discovery excludes Full, Payment Processing, Closed and Cancelled. Pending and Confirmed can qualify as Available. Activity details and My Games use the existing activity data to display Full at capacity. When a different enrollment state takes precedence, a separate capacity label shows Full. Confirmation, enrollment availability, and payment status keep their existing meanings. A stale listing can still open activity details. The backend checks current eligibility when processing a join.

Venue monitoring uses the same Activity schema and availability rules. The read derives venue scope from the current Manager account and counts only enrollments holding a place. Authorization, activity data and held counts share one PostgreSQL statement snapshot, with availability evaluated at the statement timestamp. A role or assignment change committed after that snapshot applies to the next read. The response contains public facility and activity fields.

### Payment Module

| Method and path | Purpose, authorization, and input | Success and endpoint-specific errors | Traceability |
|---|---|---|---|
| `GET /me/payment-methods` | Player. Own methods in registration time and UUID order. Input —. | `200 PaymentMethod[]`. | FR-18, FR-27, NFR-05, UC-01, UC-10 |
| `POST /me/payment-methods` | Player. Body `{}`. Register a simulated method with a server-generated identity and opaque provider reference. | `201 PaymentMethod`; `503 SIMULATOR_UNAVAILABLE`. | FR-27, NFR-05, UC-10, ADR-003 |

**Uncertain registration.** Retain POST because the operation creates a selectable simulated reference and cannot charge. A client-generated PUT would give stronger response-loss identity but would add replay and provider-registration semantics to a flow that can recover by listing. Do not retry POST automatically. After a timeout, refresh the method list and select a visible new or existing method. If none appears, allow an explicit retry. The original request may still complete, so duplicates are possible in that race. Any duplicate is another nonfinancial reference and is never charged by registration. The app must select one registered method for enrollment. Provider tokens and simulated outcomes stay internal.

### Enrollment Module

| Method and path | Purpose, authorization, and input | Success and endpoint-specific errors | Traceability |
|---|---|---|---|
| `PUT /activities/{activity_id}/enrollments/{enrollment_id}` | Player. Activity UUID and client-generated enrollment UUIDv4. Body `{payment_method_id: UUID}`. Match redelivery before checking fresh eligibility. On first acceptance check method ownership, activity state and deadline, capacity, and current enrollment. | `201 Enrollment` on first acceptance with `Location: /api/v1/me/enrollments/{enrollment_id}`; `200 Enrollment` on matching redelivery. `404 ACTIVITY_NOT_FOUND` or `PAYMENT_METHOD_NOT_FOUND`; `409 ENROLLMENT_ID_CONFLICT`, `ALREADY_ENROLLED`, `ACTIVITY_FULL`, `ENROLLMENT_CLOSED`, `ACTIVITY_PAYMENT_PROCESSING`, or `ACTIVITY_CANCELLED`. | FR-18–21, FR-27–31, FR-37–39, FR-41, FR-44–46, FR-50–51, NFR-06–08, NFR-13, UC-01 |
| `GET /me/enrollments` | Player. My Games, including own historical enrollments. Input —. Sort by acceptance time descending then UUID. | `200 Enrollment[]`. | FR-22–23, FR-30, FR-32, UC-07 |
| `GET /me/enrollments/{enrollment_id}` | Player and record owner. Fetch participation, activity confirmation, and payment status by UUID. | `200 Enrollment`; `404 ENROLLMENT_NOT_FOUND` for absent or non-owned records. | FR-22–23, FR-30, FR-32, NFR-13, UC-07 |
| `POST /me/enrollments/{enrollment_id}/cancellation` | Player and record owner. Path UUID, body `{}`. Validate held place, strict cancellation cutoff, and initial processing gate. Record cancellation and any owed refund or stop decision together. | `200 Enrollment`, including replay of an accepted player cancellation; `404 ENROLLMENT_NOT_FOUND`; `409 CANCELLATION_DEADLINE_PASSED`, `ACTIVITY_PAYMENT_PROCESSING`, or `ENROLLMENT_NOT_CANCELLABLE`. | FR-21, FR-24, FR-40, FR-42, FR-52, NFR-07–08, UC-06 |

Generate one enrollment UUID per deliberate join and reuse it across network retries. Replay an existing UUID only when player, activity, and method all match. Return its current state even after expiry, cancellation, or payment failure. A mismatch returns generic `409 ENROLLMENT_ID_CONFLICT` without revealing the stored record. A rejected request creates no record. A deliberate rejoin generates a new UUID and checks current eligibility.

A `201` means the enrollment committed. Collection and activity confirmation can still be in progress. Refresh the owned enrollment after acceptance and on screen focus, and every few seconds while active payment or compensation is processing on a visible screen. Back off and pause in the background. Stop rapid refresh for Needs Attention and show that compensation remains outstanding. The client never invokes a retry or submits a payment outcome. (FR-28–32, FR-37, FR-45–46, NFR-13)

### Notifications Module

| Method and path | Purpose, authorization, and input | Success and endpoint-specific errors | Traceability |
|---|---|---|---|
| `GET /me/notifications` | Player. List the current player's notifications. No inputs. Sort by creation time descending, then UUID ascending. | `200 Notification[]` with `id: UUID`, `type` (`activity_confirmed`, `activity_cancelled`, or `payment_failed`), `activity_id: UUID` and `created_at: UTC timestamp`. Common errors apply. | FR-33–35, FR-43, NFR-10, UC-08, ADR-001–002 |

Confirmation and cancellation notify each enrolled player holding a place at the transition. Payment failure notifies the affected player when collection reaches Failed after the allowed retry. The list has no read or unread state. Activity context is available through the existing activity detail endpoint.

## Optional contracts

| Priority | Feature and contract |
|---|---|
| Should | Login can return `429 LOGIN_RATE_LIMITED` with `Retry-After` under the approved account-and-source policy. Tracking persistence is deferred. (NFR-01, UC-03) |
| Could | `PATCH /activities/{activity_id}`, assigned-venue manager only. Require a nonempty subset of publication fields; validate the merged schedule. `200 Activity`; `404 ACTIVITY_NOT_FOUND` outside scope; `409 ACTIVITY_ALREADY_ENROLLED` if any historical enrollment exists; `409 COURT_TIME_CONFLICT`; `422 VALIDATION_ERROR`. (FR-04, FR-11–12, NFR-11, UC-12) |
| Could | Manager registration requires a separately approved way to verify and assign venue authority before adding a public route. Seeded managers support the core prototype. (FR-02, FR-04, NFR-11, UC-02) |

Venue and court administration stays outside prototype scope (FR-05–08, UC-11).

## Representative JSON

Sign-in request and successful session:

```json
{"email":"player@example.test","password":"example-passphrase-01"}
```

```json
{
  "data": {
    "access_token": "<signed-access-token>",
    "token_type": "Bearer",
    "expires_in": 3600,
    "account": {
      "id": "8ba14e66-246b-4dcb-ae8a-fa1af19432e0",
      "email": "player@example.test",
      "role": "player",
      "authorized_venue_id": null
    }
  }
}
```

Activity publication request and an example overlap error:

```json
{
  "court_id": "66c3ae5b-1e0f-40c1-bc60-980f4ef59b63",
  "sport": "badminton",
  "starts_at": "2026-12-12T18:00:00+01:00",
  "ends_at": "2026-12-12T19:00:00+01:00",
  "enrollment_deadline_at": "2026-12-12T16:00:00+01:00",
  "cancellation_deadline_at": "2026-12-12T15:00:00+01:00",
  "minimum_participants": 4,
  "maximum_participants": 8,
  "price_minor": 5000
}
```

```json
{"error":{"code":"COURT_TIME_CONFLICT","message":"This court already has an activity in that time slot."}}
```

An accepted publication returns `201 Activity` with confirmation Pending, `participant_count: 0`, and `remaining_capacity` equal to the activity maximum.

Simulated method registration takes `{}` and returns `201`:

```json
{"data":{"id":"a6909238-d571-4f2c-8a09-58b0ac293c3d","kind":"simulated","registered_at":"2026-12-12T13:00:00Z"}}
```

Enrollment request and a threshold-join response:

```json
{"payment_method_id":"a6909238-d571-4f2c-8a09-58b0ac293c3d"}
```

```json
{
  "data": {
    "id": "f60643ad-d984-46e7-9e83-d5ab6364ce39",
    "activity": {
      "id": "3fc8f100-4b79-4f72-9dfe-c6ee05f18d23",
      "sport": "badminton",
      "venue": {"id":"3bd553dd-dad5-4a2d-b1ef-e789063fc4f2","name":"Example Sports Centre","location":"Odense"},
      "court": {"id":"66c3ae5b-1e0f-40c1-bc60-980f4ef59b63","label":"Court 2","kind":"court"},
      "starts_at": "2026-12-12T17:00:00Z",
      "ends_at": "2026-12-12T18:00:00Z",
      "enrollment_deadline_at": "2026-12-12T15:00:00Z",
      "cancellation_deadline_at": "2026-12-12T14:00:00Z",
      "minimum_participants": 4,
      "maximum_participants": 8,
      "participant_count": 4,
      "remaining_capacity": 4,
      "price_minor": 5000,
      "currency": "DKK",
      "confirmation_status": "payment_processing",
      "enrollment_availability": "payment_processing"
    },
    "payment_method_id": "a6909238-d571-4f2c-8a09-58b0ac293c3d",
    "accepted_at": "2026-12-12T13:15:00Z",
    "ended_at": null,
    "participation_status": "holding_place",
    "cancellation_allowed": false,
    "payment": {"status":"processing","adjustment":null}
  }
}
```

Cancellation takes `{}` and returns the same Enrollment shape. A confirmed activity can stay Confirmed while the returned payment is `{"status":"processing","adjustment":{"kind":"refund","status":"requested"}}`. After provider confirmation the status becomes Refunded.
