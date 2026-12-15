# UI design — implementation guidance

Based on LineUp report version (15), Section 7. The following descriptions reconcile the proposed wireframes with approved requirements. They are not new requirements or a claim that the original images have been corrected.

REQUIREMENTS.md takes precedence over wireframes. Consult BUSINESS_RULES.md for domain rules. Should/Could features remain optional. Desktop concepts are outside the current mobile prototype. Use English labels (NFR-10), distinguish activity confirmation from enrollment availability and payment status, and never collect real card credentials.

## 7.1 Login screen

Purpose: authenticate players and venue managers and provide role-appropriate access.

- Email and password fields; sign-in action; validation and authentication feedback.
- Navigation to player registration (email and password, FR-01). Manager registration is Could (FR-02); preconfigured manager accounts suffice.
- Route to the appropriate role's interface after authentication.

Related: UC-03; entry point to UC-02.

## 7.2 Discover and filter sports activities

Purpose: help Derek, Sophia, Totti and Sebastian find suitable activities without organizing a group themselves.

- Available activity cards with sport, venue, scheduled time, price per player, participant count and remaining places.
- Sport filter (Must); location and date filters (Should).
- Navigation to activity details; Discover, My Games and Profile navigation as proposed in the wireframes. Profile is a navigation concept, not authorization for unrelated account-management features.

Related: UC-04.

## 7.3 Activity details screen

Purpose: provide the information needed to decide whether to join.

- Sport, venue, court/field, location, date, start/end time, cost per player, minimum required participants, maximum capacity, current enrollment count, enrollment deadline and confirmation status (FR-17).
- Show cancellation deadline and conditions to support informed enrollment and cancellation (FR-24).
- Join activity action; reflect eligibility and unavailable states. Backend remains authoritative.
- For pending activities, reaching minimum participants triggers payment collection; confirmation requires successful required payments. Maximum capacity is not the payment threshold. Joining an already confirmed activity triggers immediate collection (FR-28–31, FR-41).

Related: UC-04, UC-01.

## 7.4 Join confirmation and payment setup

Purpose: review activity details and payment conditions before enrollment.

- Summary of activity and cost per player.
- Simulated payment method registration or selection; no real card data or money transfer (FR-27, NFR-05, ADR-003).
- Explain conditional collection at minimum enrollment and immediate collection for already confirmed activities. Explain cancellation conditions.
- Confirm enrollment action; show the actual result and navigate to My Games where appropriate. Display payment or enrollment failures without implying confirmation prematurely.

Related: UC-01, UC-10.

## 7.5 My Games and status tracking

Purpose: view enrolled activities and track commitments.

- Upcoming and past activity tabs as proposed; activity cards with sport, venue, court, date/time and participant count.
- Separate activity confirmation status and individual enrollment payment status (FR-23, FR-30, FR-32).
- Cancellation action for eligible enrollments before the cancellation deadline, unavailable during activity payment processing. Explain refund conditions for paid enrollments (FR-24, FR-40, FR-52).
- In-app updates and notifications for confirmation, cancellation and payment failure if Should features are implemented (FR-33–35, FR-43).

Related: UC-06, UC-07, UC-08 (optional).

## 7.6 Venue manager dashboard

Purpose: support Henrik's publication workflow and, where implemented, monitoring of venue activities.

- Venue identity and mobile navigation; publish new activity action (Must).
- The Venue screen opens venue monitoring alongside publication. Activity cards include sport, court, Copenhagen schedule, price, enrollment count, capacity, minimum required enrollment, and separate confirmation and enrollment availability labels. The list includes unavailable and historical activities. FR-36, UC-09.
- Modify activity action only if FR-12 (Could) is implemented and no players have enrolled.
- All restricted operations must enforce role and venue authorization on the backend (FR-04, NFR-11).

Related: UC-05, UC-09 (optional), UC-12 (optional).

## 7.7 Create and edit sports activities

Purpose: publish activities and optionally modify them before any players have enrolled.

- Sport and court/field selectors using preconfigured venue data.
- Date, start time, end time, minimum required participants, maximum participant capacity, participation cost per player, enrollment deadline and cancellation deadline (FR-09).
- Publish activity action; validation feedback for invalid participant limits, overlapping court activities and invalid deadlines or end time (FR-10–11, FR-47–49).
- Edit action and eligibility feedback only if FR-12 is implemented. No draft-saving functionality is specified.

Related: UC-05, UC-12 (optional).

## Visual references

Consult report Section 7 for original wireframe images. The images are not included here. Registration and cancellation interactions must be supported even where the original wireframes do not depict them fully. Exact navigation, layouts and error presentation are implementation design decisions, subject to the approved requirements.
