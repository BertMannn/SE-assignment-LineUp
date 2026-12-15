# Business rules — implementation guide

Derived from FRs in REQUIREMENTS.md; exact requirements take precedence.

- FR-04, NFR-11: authorize venue operations against the corresponding venue.
- FR-09–11, FR-47–49: validate schedule, participant limits and court overlap. FR-12 permits modification only before any enrollment (Could).
- FR-18–21, FR-44, FR-51: authenticated player, registered payment method, open enrollment, no duplicate, available capacity, before deadline, not processing. Update participant count consistently.
- FR-28–31, FR-50: no charge before minimum; reaching minimum initiates processing and collection for enrolled players. Confirm only after required payments succeed.
- FR-37–39: one immediate additional attempt after failure; remove enrollment after failed retry and reopen place.
- FR-45–46, NFR-13: reverse successful charges from unsuccessful initial confirmation; return to pending if below minimum and deadline has not passed.
- FR-41: start collection when an enrollment in an already confirmed activity is accepted. Collection can continue after the enrollment cutoff.
- FR-24, FR-40, FR-42, FR-52: cancellation before deadline, not during processing; full refund for eligible paid cancellation; retain confirmed status after permitted cancellation below minimum.
- FR-25–26: scheduler closes enrollment at deadline and cancels activity without successful confirmation.
- FR-30: payment states pending, processing, successful, failed, reversed/refunded. Full capacity is distinct from confirmation status (FR-22).
- NFR-06–08: concurrency, idempotency and transactional integrity; consult exact fit criteria.
- ADR-003: simulated payment provider only.

## Domain distinctions

- Activity confirmation status, enrollment availability, participant capacity, individual enrollment status, and payment status are separate concepts.
- Reaching the minimum participant count triggers initial payment collection, not automatic confirmation.
- Reaching maximum capacity prevents additional enrollment but does not independently determine confirmation status.
- A confirmed activity may remain open for additional enrollment until its enrollment deadline, provided capacity remains available.
- Closing enrollment does not cancel an already confirmed activity.
- FR-50 describes the initial confirmation payment-processing state. The handling of subsequent payments for confirmed activities must be designed separately without violating FR-41 and FR-42.
- Payment status values defined in FR-30 apply to individual enrollments. The representation of individual payment attempts is an implementation decision.

## Approved detailed decisions

The [state models](STATE_MODELS.md) specify deadline ordering, retry and reversal outcomes, re-enrollment, and compensation settlement. The [database design](DATABASE_DESIGN.md) specifies transaction boundaries and stable operation identities. A matching redelivery reuses its identity. An authorized additional attempt uses a new identity. A rejected or rolled-back enrollment and an accepted enrollment followed by payment failure have different state effects under NFR-08.

Seeded managers have predefined venue assignments. Public manager registration, pre-enrollment editing, and failed-login rate limiting are deferred. See the [implementation status](IMPLEMENTATION_PLAN.md#phase-9--optional-features-and-final-verification).
