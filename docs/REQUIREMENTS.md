# Requirements and priorities

Source: LineUp report version (15). Text extracted from PDF; table alignment retained.

```text
4.1 Functional Requirements
 ID             Requirement                                                                Source

 FR-01          The system shall allow players to register an account using an email       SH-01; P1, P3, P4, P5
                address and password.

 FR-02          The system shall allow venue managers to register an account using         SH-02; P2
                an email address and password.

 FR-03          The system shall authenticate registered users using their email           SH-01, SH-02; P1–P5
                address and password.

 FR-04          The system shall restrict venue management operations to managers          SH-02, SH-03; P2
                authorized for the corresponding venue.

 FR-05          The system shall allow authorized venue managers to create a venue         SH-02; P2
                profile containing its name, location, contact information, and
                supported sports.

 FR-06          The system shall allow authorized venue managers to update their           SH-02; P2
                venue profile information.

 FR-07          The system shall allow authorized venue managers to add courts or          SH-02; P2
                fields to their venue information, specifying their type and
                participant capacity.

ID      Requirement                                                                  Source

FR-08   The system shall allow authorized venue managers to update the               SH-02; P2
        information of courts or fields belonging to their venue.

FR-09   The system shall allow authorized venue managers to publish an               SH-02; P2
        activity for a court or field, specifying the sport, date, start time, end
        time, maximum participant capacity, minimum required participants,
        participation cost per player, enrollment deadline, and cancellation
        deadline.

FR-10   The system shall reject the publication of activities whose minimum          SH-02, SH-04; P2
        required participant count exceeds their maximum participant
        capacity.

FR-11   The system shall prevent the publication of activities that overlap in       SH-02, SH-07; P2
        time on the same court or field.

FR-12   The system shall allow authorized venue managers to modify the               SH-02; P2
        details of an activity before any players have enrolled.

FR-13   The system shall display published activities that are open for              SH-01; P1, P3, P4, P5
        enrollment.

FR-14   The system shall allow players to filter activities by sport.                SH-01; P1, P3, P4, P5

FR-15   The system shall allow players to filter activities by location.             SH-01; P1, P3, P5

FR-16   The system shall allow players to filter activities by date.                 SH-01; P1, P3, P5

FR-17   The system shall display each activity's sport, venue, court or field,       SH-01, SH-02; P1–P5
        location, date, start time, end time, participation cost, minimum and
        maximum participant counts, current enrollment count, enrollment
        deadline, and confirmation status.

FR-18   The system shall allow authenticated players with a registered               SH-01; P1, P3, P4, P5
        payment method to enroll in activities that have available places and
        are open for enrollment.

FR-19   The system shall reject an enrollment attempt if the player is already       SH-01, SH-02; P1, P4
        enrolled in the selected activity.

FR-20   The system shall reject enrollment attempts when an activity has             SH-01, SH-02; P2, P4
        reached its maximum participant capacity.

FR-21   The system shall update the current participant count after each             SH-01, SH-02; P2, P4
        successful enrollment or cancellation.

FR-22   The system shall display an activity as full when its maximum                SH-01; P1, P3, P4
        participant capacity has been reached.

FR-23   The system shall allow players to view the activities in which they are      SH-01; P1, P3, P4, P5
        enrolled.

FR-24   The system shall allow players to cancel their enrollment before the         SH-01; P1, P3, P4
        activity's cancellation deadline, except while the activity is in the
        payment-processing state.

ID      Requirement                                                             Source

FR-25   The system shall close enrollment automatically when an activity's      SH-01, SH-02; P2, P4
        enrollment deadline is reached.

FR-26   The system shall mark an activity as cancelled when its enrollment      SH-01, SH-02; P2, P4
        deadline is reached without successful confirmation.

FR-27   The system shall allow players to register a payment method through     SH-01, SH-05; P1, P3,
        an external payment service.                                            P4, P5

FR-28   The system shall prevent payment collection for enrollments in an       SH-01, SH-02, SH-05;
        unconfirmed activity until its minimum required participant count       P1, P2, P3
        has been reached.

FR-29   The system shall request payment collection through the payment         SH-01, SH-02, SH-05;
        service for each enrolled player when the activity reaches its          P1, P2, P3
        minimum required participant count.

FR-30   The system shall record each enrollment's payment status as             SH-01, SH-02, SH-05;
        pending, processing, successful, failed, or reversed/refunded.          P1, P2, P3

FR-31   The system shall mark an activity as confirmed when its minimum         SH-01, SH-02, SH-05;
        required participant count has been reached and the required            P2, P4
        payments have succeeded.

FR-32   The system shall allow players to view the confirmation and payment     SH-01; P1, P3, P4, P5
        status of their enrolled activities.

FR-33   The system shall create an in-app notification for each enrolled        SH-01; P1, P3, P4, P5
        player when their activity becomes confirmed.

FR-34   The system shall create an in-app notification for each enrolled        SH-01; P1, P3, P4, P5
        player when their activity is cancelled.

FR-35   The system shall create an in-app notification for a player when        SH-01, SH-05; P1, P3,
        payment collection for their enrollment fails.                          P4, P5

FR-36   The system shall allow authorized venue managers to view the            SH-02; P2
        current participant count and confirmation status of activities
        published for their venue.

FR-37   The system shall allow a player one additional payment attempt          SH-01, SH-05; P1, P3, P5
        immediately after an initial payment failure, within the same
        payment workflow.

FR-38   The system shall remove a player's enrollment if the additional         SH-01, SH-02, SH-05;
        payment attempt fails.                                                  P2, P4

FR-39   The system shall reopen a place when an enrollment is removed           SH-01, SH-02; P2, P4
        following unsuccessful payment.

FR-40   The system shall request a full refund through the payment service      SH-01, SH-02, SH-05;
        when a player cancels a paid enrollment before the cancellation         P1, P3, P4
        deadline.

FR-41   The system shall initiate payment collection for a new enrollment in    SH-01, SH-05; P1, P3, P4
        an already confirmed activity when the enrollment is accepted.

ID       Requirement                                                                  Source

FR-42    The system shall retain an activity's confirmed status if permitted          SH-01, SH-02; P2, P4
         cancellations reduce its participant count below the minimum
         required number.

FR-43    The system shall allow players to view their in-app notifications.           SH-01; P1, P3, P4, P5

FR-44    The system shall prevent enrollment after an activity's enrollment           SH-01, SH-02; P2, P4
         deadline.

FR-45    The system shall request reversal of all successful charges made             SH-01, SH-02, SH-05;
         during an unsuccessful initial activity-confirmation attempt.                P1, P2, P3

FR-46    The system shall return an activity to pending enrollment after an           SH-01, SH-02, SH-05;
         unsuccessful initial payment attempt when the remaining enrolled             P2, P4
         participants are below the minimum required count and the
         enrollment deadline has not passed.

FR-47    The system shall reject activity publication if the enrollment deadline      SH-02, SH-04; P2
         occurs after the activity's start time.

FR-48    The system shall reject activity publication if the cancellation             SH-01, SH-02; P2, P3
         deadline occurs after the activity's start time.

FR-49    The system shall reject activity publication if the activity's end time is   SH-02, SH-04; P2
         not later than its start time.

FR-50    The system shall mark an activity as payment processing when its             SH-01, SH-02, SH-05;
         minimum required participant count has been reached and initial              P2, P4
         payment collection begins.

FR-51    The system shall reject new enrollments while an activity is in the          SH-01, SH-02, SH-05;
         payment-processing state.                                                    P2, P4

FR-52    The system shall reject enrollment cancellations while an activity is in     SH-01, SH-02, SH-05;
         the payment-processing state.                                                P2, P4

4.2 Non-Functional Requirements
ID       Category             Requirement                             Measure (fit criterion)     Source

NFR-01   Security             The system shall temporarily            After five failed login     SH-01, SH-
                              restrict repeated failed                attempts for the same       02, SH-04
                              authentication attempts.                account-and-source
                                                                      combination within ten
                                                                      minutes, further
                                                                      attempts from that
                                                                      combination are
                                                                      rejected for fifteen
                                                                      minutes.

NFR-02   Performance          The system shall return activity        At least 95% of 100         SH-01; P1,
                              search and filtering results within     requests complete           P3, P5
                                                                      within two seconds

ID       Category         Requirement                          Measure (fit criterion)     Source

                          two seconds under the defined        using a dataset of 100
                          test workload.                       activities and ten
                                                               concurrent users.

NFR-03   Usability        The system shall support efficient   At least four out of five   SH-01; P1,
                          activity discovery and enrollment    representative first-time   P3, P5
                          for first-time users.                users successfully find
                                                               and enroll in an
                                                               available activity within
                                                               three minutes without
                                                               assistance, using
                                                               prepared accounts and
                                                               payment methods.

NFR-04   Security         The system shall protect stored      All stored passwords        SH-01, SH-
                          user passwords and transmitted       use salted password         02, SH-04,
                          authentication credentials.          hashing, and all            SH-08
                                                               authentication requests
                                                               are transmitted using
                                                               HTTPS.

NFR-05   Security         The system shall avoid storing       Database and source-        SH-01, SH-
                          sensitive payment card credentials   code inspection             05, SH-08
                          in its application database.         confirms that raw card
                                                               numbers and CVV
                                                               values are not stored;
                                                               only payment-provider
                                                               references and non-
                                                               sensitive payment
                                                               metadata are retained.

NFR-06   Reliability      The system shall prevent over-       When twenty                 SH-01, SH-
                          enrollment during concurrent         simultaneous                02; P2, P4
                          enrollment requests.                 enrollment attempts
                                                               compete for one
                                                               remaining place, no
                                                               more than one succeeds
                                                               and the final enrollment
                                                               count does not exceed
                                                               capacity.
NFR-07   Reliability      The system shall prevent duplicate   Repeating the same          SH-01, SH-
                          charges when a payment               payment operation ten       02, SH-05
                          operation is retried or triggered    times with the same
                          multiple times.                      idempotency key results
                                                               in no more than one
                                                               successful charge,
                                                               verified using the
                                                               simulated payment
                                                               provider.
NFR-08   Data integrity   The system shall preserve            For every failed-           SH-01, SH-
                          consistent enrollment data when      enrollment test case,       02, SH-04
                          an enrollment operation fails.       the participant count
                                                               and existing enrollment

ID       Category          Requirement                          Measure (fit criterion)     Source

                                                                records remain
                                                                unchanged.
NFR-09   Compatibility     The system shall support core        Registration,               SH-01; P1,
                           player workflows on Android and      authentication,             P3, P4, P5
                           iOS.                                 payment, activity
                                                                discovery, filtering,
                                                                enrollment, and
                                                                enrollment cancellation
                                                                pass the same test
                                                                scenarios on one
                                                                supported Android
                                                                version and one
                                                                supported iOS version.
NFR-10   Usability         The system shall provide essential   All navigation labels,      SH-01; P1,
                           navigation and activity              form labels, validation     P5
                           information in English.              messages, and activity
                                                                information field labels
                                                                used in the defined
                                                                workflows are available
                                                                in English.
NFR-11   Security          The system shall prevent             All defined                 SH-02, SH-
                           unauthorized access to venue         authorization test cases    03, SH-04
                           management operations.               confirm that a player or
                                                                manager without
                                                                permission cannot
                                                                create, update, or
                                                                access restricted
                                                                management data for
                                                                another venue.
NFR-12   Maintainability   The system shall separate            Replacing one               SH-03, SH-
                           payment-provider integration         simulated payment-          04, SH-05
                           from activity enrollment and         provider
                           confirmation logic.                  implementation with
                                                                another test
                                                                implementation
                                                                requires no changes to
                                                                the enrollment or
                                                                confirmation business
                                                                logic, verified through
                                                                automated integration
                                                                tests.
NFR-13   Data integrity    The system shall preserve            In all defined simulated    SH-01, SH-
                           consistent activity, enrollment,     payment-failure test        02, SH-04,
                           and payment states during            scenarios, no activity is   SH-05
                           unsuccessful initial confirmation    marked confirmed
                           attempts.                            unless its required
                                                                payments succeed, and
                                                                all successful payments
                                                                from an unsuccessful
                                                                initial confirmation

ID   Category   Requirement                        Measure (fit criterion)    Source

                                                   attempt are marked as
                                                   reversed.
```

# MoSCoW prioritization

Source: LineUp report version (15). Text extracted from PDF; table alignment retained.

```text
5.1 Chosen Method and Motivation
The MoSCoW method was chosen because it distinguishes essential system behavior from
functionality that can be deferred without compromising the project's core purpose. The team
prioritized the requirements from Section 4 through group brainstorming and stakeholder and
persona analysis, considering their importance to the main user workflows, technical dependencies,
risks, and estimated implementation effort.
Must-have requirements are essential to LineUp's core functionality, including activity publication,
discovery, enrollment, capacity management, conditional confirmation, and payment consistency.
Should-have requirements provide important improvements that are not strictly necessary for the
initial prototype, while Could-have requirements offer additional convenience. Won't-have
requirements remain part of the intended system specification but are excluded from the current
prototype scope.
Dependencies were considered to avoid prioritizing a required operation without the functionality
necessary to support it. The resulting classification will guide the implementation of the working
prototype in Section 9, using preconfigured venue data and simulated payment processing where
appropriate.

5.2 Prioritized Requirements
 ID            Requirement (short)             Priority             Justification

 FR-01         Player registration             Must                 Players need accounts to enroll and
                                                                    manage participation.

 FR-02         Venue manager registration      Could                Managers can use preconfigured accounts
                                                                    in the prototype.

ID      Requirement (short)            Priority            Justification

FR-03   User authentication            Must                Identifies players and managers before
                                                           protected operations.
FR-04   Venue management               Must                Prevents managers from modifying
        authorization                                      another venue's data.
FR-05   Create venue profiles          Won't               Venues will be preconfigured in the
                                                           prototype.
FR-06   Update venue profiles          Won't               Venue administration is not essential to
                                                           the main workflow.
FR-07   Add courts or fields           Won't               Preconfigured courts are sufficient for
                                                           activity publication.
FR-08   Update courts or fields        Won't               Court administration can be deferred.

FR-09   Publish sports activities      Must                Enables venues to provide activities for
                                                           players to join.
FR-10   Validate minimum and           Must                Prevents invalid confirmation thresholds.
        maximum participants
FR-11   Prevent overlapping court      Must                Prevents double-booking of the same court
        activities                                         or field, ensuring reliable activity
                                                           scheduling.
FR-12   Modify activities before       Could               Useful for managers but not essential to
        enrollment                                         demonstrating publication and enrollment.
FR-13   Display available activities   Must                Core activity discovery functionality.

FR-14   Filter by sport                Must                Helps players find relevant games.

FR-15   Filter by location             Should              Improves discovery across multiple venues.

FR-16   Filter by date                 Should              Helps players find activities that fit their
                                                           availability.
FR-17   Display activity details       Must                Players need sufficient information before
                                                           enrolling.
FR-18   Enroll with registered         Must                Central participation action and
        payment method                                     prerequisite for conditional payment.
FR-19   Prevent duplicate enrollment   Must                Ensures accurate participant counts.

FR-20   Enforce participant capacity   Must                Prevents overbooking.

FR-21   Update participant counts      Must                Supports capacity management and
                                                           confirmation thresholds.
FR-22   Display full activity status   Should              Improves clarity; capacity restrictions
                                                           remain enforced independently.
FR-23   View enrolled activities       Must                Helps players track their commitments.

ID      Requirement (short)              Priority            Justification

FR-24   Cancel enrollment before         Must                Supports the agreed cancellation policy.
        deadline
FR-25   Close enrollment at deadline     Must                Enforces the enrollment period.

FR-26   Cancel activities without        Must                Resolves activities that fail to meet
        successful confirmation                              confirmation conditions.
FR-27   Register payment method          Must                Supports payment eligibility; simulated
                                                             methods are used in the prototype.
FR-28   Prevent premature payment        Must                Protects players from charges before
        collection                                           minimum enrollment.
FR-29   Collect payments at              Must                Implements LineUp's conditional payment
        minimum enrollment                                   concept.
FR-30   Record payment status            Must                Supports confirmation and payment-failure
                                                             handling.
FR-31   Confirm activity after           Must                Defines the central confirmation rule.
        successful payments
FR-32   View confirmation and            Must                Gives players visibility into their
        payment status                                       participation.
FR-33   Notify players of                Should              Keeps participants informed without
        confirmation                                         manually checking activities.
FR-34   Notify players of cancellation   Should              Helps players avoid attending cancelled
                                                             activities.
FR-35   Notify players of payment        Should              Helps players understand unsuccessful
        failure                                              payment attempts.
FR-36   Venue manager views              Should              Helps venues prepare for scheduled
        participant counts and status                        activities.
FR-37   Retry failed payment once        Must                Improves recovery from temporary
                                                             payment failures.
FR-38   Remove enrollment after          Must                Prevents unpaid enrollments from
        failed retry                                         satisfying confirmation conditions.
FR-39   Reopen place after payment       Must                Restores accurate capacity following
        failure                                              removal.
FR-40   Refund eligible cancelled        Must                Supports the cancellation policy for paid
        enrollments                                          participants.
FR-41   Charge late joiners of           Must                Supports additional enrollment after initial
        confirmed activities                                 confirmation.
FR-42   Retain confirmation after        Must                Prevents automatic reversal of confirmed
        permitted cancellations                              activities.
FR-43   View in-app notifications        Should              Allows players to access the notifications
                                                             generated for confirmation, cancellation,
                                                             and payment failures.
FR-44   Reject enrollment after          Must                Prevents invalid late enrollments.
        deadline

ID       Requirement (short)            Priority            Justification

FR-45    Reverse charges after failed   Must                Prevents retaining charges from
         initial confirmation                               unsuccessful confirmation attempts.
FR-46    Return unsuccessful            Must                Allows activities to recover when
         confirmation to pending                            enrollment remains open.
FR-47    Validate enrollment deadline   Must                Prevents invalid activity schedules.

FR-48    Validate cancellation          Must                Ensures cancellation rules are meaningful.
         deadline
FR-49    Validate activity end time     Must                Prevents invalid activity durations.

FR-50    Enter payment-processing       Must                Supports consistent confirmation and
         state                                              payment transitions.
FR-51    Block enrollment during        Must                Prevents conflicting enrollment changes
         payment processing                                 during confirmation.
FR-52    Block cancellation during      Must                Prevents conflicting cancellation changes
         payment processing                                 during confirmation.
NFR-01   Failed-login rate limiting     Should              Improves authentication security; can
                                                            follow basic access control.

NFR-02   Search performance             Should              Fast discovery improves usability, but
                                                            initial workloads are limited.

NFR-03   First-time enrollment          Should              Validates whether new players can
         usability                                          complete the central workflow efficiently.
NFR-04   Password and credential        Must                Essential security protection for user
         protection                                         accounts.
NFR-05   Secure payment data            Must                Prevents sensitive card credentials from
         handling                                           being stored by LineUp.
NFR-06   Concurrent enrollment safety   Must                Protects activity capacity and enrollment
                                                            correctness.
NFR-07   Payment idempotency            Must                Prevents duplicate simulated or real
                                                            charges.
NFR-08   Enrollment data integrity      Must                Prevents failed operations from corrupting
                                                            enrollment records.
NFR-09   Android and iOS                Should              Supports the intended cross-platform
         compatibility                                      system, but prototype testing can use a
                                                            narrower environment.
NFR-10   English interface              Must                Ensures the interface is usable by the
                                                            project's international target users.
NFR-11   Venue authorization security   Must                Prevents unauthorized access to venue
                                                            management operations.
NFR-12   Replaceable payment            Should              Supports modularity and future integration
         provider                                           without changing business logic.
NFR-13   Payment and confirmation       Must                Prevents incorrect confirmation or
         consistency                                        payment states after failures.

5.3 Summary
The MoSCoW prioritization classified LineUp's 65 requirements into 46 Must-have, 13 Should-have, 2
Could-have, and 4 Won't-have requirements. Must-have requirements cover the essential workflows
of activity publication, discovery, enrollment, capacity management, conditional confirmation,
payment processing, cancellation, and refunds, together with critical security, reliability, and data
integrity constraints.
Should-have requirements primarily improve activity discovery, user communication, venue
operations, and usability, while Could-have requirements provide additional convenience. The Won't-
have requirements concern venue and court administration, which will be represented using
preconfigured data in the prototype.
The prototype will prioritize the core workflow using simulated payment methods and payment
outcomes rather than real financial transactions. Additional functionality will be implemented if time
permits, with priority given to ensuring that the essential features are functional, consistent, and
testable. The implementation scope and any simplified or incomplete requirements will be
documented in Section 9.
```

