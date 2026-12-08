# Business rules — implementation guide

Derived from FRs in REQUIREMENTS.md; exact requirements take precedence.

- FR-04, NFR-11: authorize venue operations against the corresponding venue.
- FR-09–11, FR-47–49: validate schedule, participant limits and court overlap. FR-12 permits modification only before any enrollment (Could).
- FR-18–21, FR-44, FR-51: authenticated player, registered payment method, open enrollment, no duplicate, available capacity, before deadline, not processing. Update participant count consistently.
- FR-28–31, FR-50: no charge before minimum; reaching minimum initiates processing and collection for enrolled players. Confirm only after required payments succeed.
- FR-37–39: one immediate additional attempt after failure; remove enrollment after failed retry and reopen place.
- FR-45–46, NFR-13: reverse successful charges from unsuccessful initial confirmation; return to pending if below minimum and deadline has not passed.
- FR-41: collect payment on accepted enrollment in an already confirmed activity.
- FR-24, FR-40, FR-42, FR-52: cancellation before deadline, not during processing; full refund for eligible paid cancellation; retain confirmed status after permitted cancellation below minimum.
- FR-25–26: scheduler closes enrollment at deadline and cancels activity without successful confirmation.
- FR-30: payment states pending, processing, successful, failed, reversed/refunded. Full capacity is distinct from confirmation status (FR-22).
- NFR-06–08: concurrency, idempotency and transactional integrity; consult exact fit criteria.
- ADR-003: simulated payment provider only.

## Open decisions (not approved requirements)
Resolve deadline expiry during in-flight payments, retry/reversal failure handling, payment attempt versus enrollment status representation, re-enrollment after cancellation, and how preconfigured managers are assigned to venues before implementing affected operations. The approved state and database models record the scheduling timezone, deadline boundaries, and which states reserve a court. [State models](STATE_MODELS.md#timing-recovery-and-scheduling-policies) · [Database design](DATABASE_DESIGN.md#integrity-and-indexes)

## Domain distinctions

- Activity confirmation status, enrollment availability, participant capacity, individual enrollment status, and payment status are separate concepts.
- Reaching the minimum participant count triggers initial payment collection, not automatic confirmation.
- Reaching maximum capacity prevents additional enrollment but does not independently determine confirmation status.
- A confirmed activity may remain open for additional enrollment until its enrollment deadline, provided capacity remains available.
- Closing enrollment does not cancel an already confirmed activity.
- FR-50 describes the initial confirmation payment-processing state. The handling of subsequent payments for confirmed activities must be designed separately without violating FR-41 and FR-42.
- Payment status values defined in FR-30 apply to individual enrollments. The representation of individual payment attempts is an implementation decision.

## Additional decisions requiring approval

- Transaction boundaries and recovery from interrupted payment workflows.
- Idempotency key generation and the distinction between retrying a request and initiating an additional payment attempt.
- Whether the additional payment attempt is automatic or requires player interaction.
- How successful reversals affect subsequent payment collection attempts.
- How failed enrollment operations are distinguished from accepted enrollments followed by unsuccessful payments under NFR-08.

Resolve these decisions before implementing the affected functionality. Do not treat proposed solutions as approved requirements.
