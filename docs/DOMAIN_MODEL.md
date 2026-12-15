# LineUp conceptual domain model

This document records the approved design from Tasks 1.3.1 and 1.3.2, including the ConfirmationRun refinement. [Requirements](REQUIREMENTS.md) and [Architecture and ADRs](ARCHITECTURE.md) remain authoritative for original requirements, priorities, and architecture. The chosen entities, ownership, and cardinalities below are subsequent design decisions. [State models](STATE_MODELS.md) defines their lifecycle behavior and records the decisions that resolve the relevant open items in [Business rules](BUSINESS_RULES.md).

## Entities and ownership

| Entity | Essential attributes and responsibility | Ownership and lifecycle | Requirement and use-case traceability |
|---|---|---|---|
| User | Identity, email, salted password hash, and one role: Player or Venue Manager. | Each seeded manager is authorized for exactly one venue. Several managers may share a venue. Players have no manager venue assignment. | FR-01, FR-03–04, NFR-04, NFR-11, UC-02–03, UC-05 |
| Venue | Identity, name, location, and descriptive contact information and supported sports where supplied with the seed data. | Preconfigured scope of manager authorization. A venue groups its courts. | FR-04–06, FR-09, FR-17, NFR-11, UC-04–05 |
| Court | Identity, display label, and kind (court or field). Seeded sport type and participant capacity are descriptive where known. | Belongs to one venue and can host many activities over time. The activity maximum governs enrollment. | FR-07–09, FR-11, FR-17, FR-20, UC-04–05 |
| Activity | Identity, sport, start and end, minimum participants, maximum capacity, price per player, both deadlines, and confirmation state. | Uses one court and inherits its venue. Venue authorization governs publication. The activity maximum is the authoritative capacity. | FR-09–11, FR-13–14, FR-17, FR-20–21, FR-25–26, FR-28–31, FR-41–42, FR-44–52, NFR-06, NFR-13, UC-01, UC-04–05 |
| Enrollment | Identity, player, activity, selected payment method, acceptance time, and participation state. The FR-30 payment status describes the enrollment's collection and compensation outcomes. | Links one player and one activity. Cancellation or removal frees the place and preserves history. An eligible rejoin creates a new enrollment. | FR-18–24, FR-30, FR-32, FR-37–42, FR-44, FR-51–52, NFR-06, NFR-08, UC-01, UC-06–07 |
| PaymentMethod | Identity and an opaque simulated provider reference. | Belongs to one player. Each accepted enrollment selects one method belonging to that player. The original and additional attempts use the same method. | FR-18, FR-27, NFR-05, UC-01, UC-10 |
| ConfirmationRun | Identity, activity, phase, and termination reason when unsuccessful. Identifies the frozen cohort through its payments. | Belongs to one activity. An activity may have several historical runs and at most one unsettled run. A run can remain unsettled after its activity is cancelled. | FR-29–31, FR-45–46, FR-50–52, NFR-07, NFR-13, UC-01 |
| Payment | Identity, collection amount, workflow state, and collection context. | Belongs to one enrollment. An initial run has one Payment for each cohort member. A confirmed-activity join has a Payment outside any run. A surviving enrollment may participate in a later run after reversal. | FR-28–31, FR-37, FR-41, FR-45–46, NFR-07, NFR-13, UC-01, UC-07 |
| PaymentAttempt | Identity for idempotent submission, original or additional attempt, outcome, and provider reference when available. | Belongs to one Payment, which has at most two collection attempts. Replaying a submission preserves the attempt identity. | FR-30, FR-37–39, FR-45, NFR-07, NFR-13, UC-01 |
| PaymentAdjustment | Identity for idempotent submission, Refund or Reversal kind, full charge amount, outcome, and provider reference when available. | Targets exactly one successful charge attempt. At most one logical full adjustment applies to that charge. A charge and its adjustment retain separate outcomes. | FR-40, FR-45, NFR-07, NFR-13, UC-01, UC-06 |
| Notification | Confirmation, activity cancellation, or terminal payment failure event with a creation time. | Belongs to one enrollment, which identifies the player and activity. At most one event of each type per enrollment. | FR-33–35, FR-43, UC-08 |

```mermaid
classDiagram
    User "0..*" --> "0..1" Venue : manager authorization
    Venue "1" -- "0..*" Court : contains
    Court "1" -- "0..*" Activity : hosts
    User "1" -- "0..*" Enrollment : participates as player
    Activity "1" -- "0..*" Enrollment : has
    Enrollment "1" -- "0..*" Notification : receives
    User "1" -- "0..*" PaymentMethod : registers as player
    Enrollment "0..*" --> "1" PaymentMethod : selects
    Activity "1" -- "0..*" ConfirmationRun : initial confirmation history
    Enrollment "1" -- "0..*" Payment : collection history
    ConfirmationRun "0..1" -- "1..*" Payment : freezes cohort through
    Payment "1" *-- "0..2" PaymentAttempt : contains
    PaymentAttempt "1" -- "0..1" PaymentAdjustment : charge compensated by
```

The optional venue association in the diagram reflects both roles. It is mandatory for a seeded manager and absent for a player. A Payment belongs to a run exactly when it represents initial confirmation collection. The run and the enrollment must belong to the same activity.

## Requirements and approved invariants

- **Authorization and scheduling.** Venue operations require the manager role and authorization for the court's venue (FR-04, NFR-11). Participant limits are positive with minimum at most maximum. Court intervals are half-open, and a cancelled activity releases its slot. Both deadlines are at or before activity start, and end follows start. Facility capacity adds no separate publication or enrollment constraint. (FR-09–11, FR-47–49, UC-05)
- **Participation and capacity.** At most one enrollment per player and activity currently holds a place. A held place counts even when payment is pending. Rejected joins leave existing enrollments and their count unchanged. A terminal payment failure after acceptance releases a place and preserves the record. The activity maximum limits current places. (FR-18–21, FR-38–39, NFR-06, NFR-08, UC-01)
- **Atomic threshold.** The accepted enrollment that reaches the minimum enters initial Payment Processing and establishes the exact cohort in one indivisible operation. Initial processing blocks joins and player cancellations. The threshold starts collection, and the activity confirms only after all required payments succeed before enrollment closes. (FR-28–31, FR-50–52, NFR-13, UC-01)
- **Payment identity and compensation.** An original attempt and its automatic additional attempt use distinct operation identities for the same selected method. A delivery retry uses the original operation identity. A paid eligible cancellation requires a full refund. Unsuccessful initial confirmation requires reversal of every successful charge in that run. Preserve unpaid, failed, and compensated history. (FR-30, FR-37–40, FR-45, NFR-07, NFR-13, UC-01, UC-06–07)

## State and architecture boundaries

Activity confirmation, enrollment window, capacity, individual participation, and individual payment status answer separate questions. The approved [database design](DATABASE_DESIGN.md) derives availability and counts from lifecycle records and deadlines and derives FR-30 status from recorded collection, attempt, and adjustment outcomes. (FR-13, FR-17–26, FR-30–32, FR-41–42)

Enrollment coordinates ConfirmationRun, Activity owns its confirmation transition, and Payment owns payment operations and outcomes. **Payment Integration provides `IPaymentProvider`, and the Payment Module requires it.** The Deadline Scheduler delegates operations using the existing module boundaries. The simulator handles no real money or card credentials. Its operation identities and outcomes must survive backend restarts, including missed responses and races with stopping collection. Provider records belong to the integration boundary. (ADR-001–003, NFR-05, NFR-07, NFR-12–13)

## Delivered and deferred scope

P9.03 persists notifications using the enrollment to resolve the player and activity. Location and date filters, the Full label, and venue monitoring use existing entities (FR-15–16, FR-22, FR-36, UC-04, UC-09). Public manager registration and activity editing are deferred (FR-02, FR-12, UC-02, UC-12). Preconfigured venues and courts support publication. Facility administration is outside the prototype scope (FR-05–08, UC-11).
