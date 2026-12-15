# Use cases

Source: LineUp report version (15), Section 6. The prototype scope column is derived from Section 5, not a separate approved use-case prioritization.

Players and Venue Managers are the primary actors. Payment Service is a supporting actor, represented by the simulated provider in the prototype (ADR-003).

| ID | Use case | Primary actor | Description | Related requirements | Prototype scope |
|---|---|---|---|---|---|
| UC-01 | Enroll in sports activity | Player | Join an available activity with a registered payment method. Collect payment at minimum enrollment or immediately for an already confirmed activity. | FR-18–22, FR-28–31, FR-37–39, FR-41, FR-44–46, FR-50–51 | Core; FR-22 is Should. |
| UC-02 | Register user account | Player / Venue Manager | Create an account with email, password and information required for the role. | FR-01, FR-02, NFR-04 | Player registration Must and delivered. Manager registration Could and deferred. |
| UC-03 | Log in to system | Player / Venue Manager | Authenticate and access role-appropriate features. | FR-03, NFR-01, NFR-04 | Core and delivered. Rate limiting (NFR-01, Should) is deferred. |
| UC-04 | Discover sports activities | Player | Browse activities, filter by sport, location or date, and inspect details. | FR-13–17, FR-22, NFR-02, NFR-10 | Core; location/date filters, full display and search performance are Should. |
| UC-05 | Publish sports activity | Venue Manager | Publish an activity for an available court or field, setting schedule, capacity, cost and enrollment conditions. | FR-04, FR-09–11, FR-47–49, NFR-11 | Core. |
| UC-06 | Cancel activity enrollment | Player | Cancel before the cancellation deadline, except during activity payment processing; request a refund for an eligible paid enrollment. | FR-21, FR-24, FR-40, FR-42, FR-52 | Core. |
| UC-07 | View enrolled activities and status | Player | View enrolled activities, confirmation and payment status. | FR-23, FR-32 | Core. |
| UC-08 | View in-app notifications | Player | Read notifications about confirmation, cancellation and failed payments. | FR-33–35, FR-43 | Should, delivered. |
| UC-09 | View venue activity status | Venue Manager | View participant counts and confirmation status for activities published for the manager's venue. | FR-04, FR-36, NFR-11 | Should functionality, delivered. Authorization remains Must. |
| UC-10 | Register payment method | Player | Register a payment method through the payment service to enable enrollment. | FR-18, FR-27, NFR-05 | Core; simulated provider only. |
| UC-11 | Update venue facilities | Venue Manager | Update venue and court or field information. | FR-04, FR-06, FR-08, NFR-11 | Outside prototype scope; venue and court data are preconfigured. |
| UC-12 | Modify published activity | Venue Manager | Modify a published activity before any players have enrolled. | FR-12, NFR-11 | Could, deferred. Authorization remains Must. |

## Implementation guidance

- REQUIREMENTS.md governs exact behavior and priorities. A use case does not promote optional requirements to Must.
- Preconfigured manager accounts, venue assignments and courts support the core publication workflow. Do not implement venue/court administration (FR-05–08).
- Payment registration, collection, retries and refunds use simulated outcomes only; no real card credentials or financial transactions.
- Consult BUSINESS_RULES.md for constraints and unresolved decisions. The table is a summary, not a fully dressed use-case specification.
