# Architecture and ADRs

Source: LineUp report version (15). Text extracted from PDF; table alignment retained.

```text
8.1 Architecture Overview
LineUp adopts three complementary architectural styles: Client–Server, Layered Architecture, and
Modular Monolith. These styles support the system's core workflows while keeping development,
testing, and deployment manageable for a small development team. Since activity enrollment,
capacity management, and payment processing require close coordination, a modular monolith
allows these operations to be managed within a single backend while maintaining clear separation of
responsibilities.

Architectural styles:

    •   Client–Server: A cross-platform mobile client communicates with a centralized backend via a
        REST API. Players and venue managers use the same application, with server-side role-based
        access control determining available functionality. Centralizing domain rules and state
        management allows the backend to validate client requests, enforce authorization, and
        maintain a single source of truth.

    •   Layered Backend: The backend separates concerns into three layers: an API Layer (HTTP
        routing and input validation), a Business Logic Layer (domain rules, state transitions, and
        deadline processing), and a Data Access Layer (persistence and transactional database
        operations).

    •   Modular Monolith: Within the business logic layer, functionality is divided into cohesive
        modules (Authentication, Venue, Activity, Enrollment, Payment, Notification, and Deadline
        Scheduler) packaged as a single deployable application. This avoids the network latency,
        distributed transactions, and deployment overhead of microservices while keeping module
        interfaces distinct.

Technology stack:

The mobile client is developed in TypeScript using React Native and Expo, while the backend uses
Python with FastAPI. Persistent data is stored in PostgreSQL, accessed through SQLAlchemy with
Alembic managing schema migrations (ADR-002), and verified with pytest.

Implementation:

In the target architecture, the mobile application communicates with a hosted backend over HTTPS.
The backend accesses a managed PostgreSQL instance through its data access layer and
communicates with an external payment provider through the payment integration component. For
the local prototype, the mobile client runs via Expo on a device or emulator, while FastAPI and
PostgreSQL run in separate Docker containers orchestrated via Docker Compose. Venue and court
data are preconfigured and a simulated payment provider replaces live financial processing (ADR-
003).

The Deadline Scheduler runs periodically within the backend application, independently of incoming
client requests. It checks for expired enrollment deadlines and delegates the corresponding activity
closure or cancellation operations to the relevant business logic modules.

Support for Non-Functional requirements:

 Quality           Related   Architectural Mechanism
 Attribute         NFRs

 Data Integrity    NFR-06,   Atomic PostgreSQL transactions with row-level locking prevent over-
 & Reliability     NFR-07,   enrollment under concurrent requests (NFR-06) and keep participant counts
                   NFR-08,   consistent when operations fail (NFR-08). Persistent payment records with
                   NFR-13    idempotency keys prevent duplicate charges (NFR-07), while explicit state
                             transitions (payment-processing, confirmed, pending) and compensating
                             refunds/reversals preserve consistency after failed confirmation payments
                             (NFR-13).

 Security          NFR-01,   Centralized authentication enforces salted password hashing, HTTPS transport
                   NFR-04,   (NFR-04), and temporary login restrictions based on the account-and-source
                   NFR-05,   combination after repeated failed authentication attempts (NFR-01). Server-
                   NFR-11    side checks validate user roles and venue ownership (NFR-11), while storing
                             only payment-provider tokens avoids retaining raw card credentials (NFR-05).

 Maintainability   NFR-12    Isolating external payment operations behind an abstract payment-provider
                             interface decouples domain logic from provider specifics, enabling the
                             simulated provider to be swapped without modifying core rules.

 Compatibility     NFR-03,   A shared React Native codebase supports consistent Android and iOS
 & Usability       NFR-09,   workflows (NFR-09), while the presentation layer provides English interface
                   NFR-10    labels (NFR-10), streamlined navigation, and a consistent activity discovery
                             and enrollment workflow to support first-time users (NFR-03).

 Performance       NFR-02    Server-side filtering using indexed PostgreSQL queries minimizes data transfer
                             and supports fast activity discovery.

8.2 Component Diagram
The component diagram shows how the different parts of LineUp work together. The mobile
application communicates with the backend through a REST API, while the backend modules handle
the business logic and access the database through the data access layer. Payment integration is
kept separate from the rest of the business logic so that the simulated provider used in the
prototype can later be replaced by a real payment service.

                              Figure 8.1: Component diagram of LineUp

 Component              Responsibility                                  Provided / required interfaces

 Mobile Application     Displays the player and venue manager           Requires: IRestAPI
                        interfaces, handles user input, and
                        communicates with the backend.

 Component               Responsibility                                    Provided / required interfaces

 API Layer               Receives requests from the mobile application,    Provides: IRestAPI. Requires:
                         validates input, and delegates operations to      IAuthentication, IVenue,
                         the appropriate modules.                          IActivity, IEnrollment,
                                                                           IPayment, INotification

 Authentication Module   Handles account registration, login, and access   Provides: IAuthentication.
                         control.                                          Requires: IDataAccess

 Venue Module            Manages venue and court information,              Provides: IVenue. Requires:
                         including venue ownership.                        IDataAccess
 Activity Module         Handles activity publication, discovery,          Provides: IActivity. Requires:
                         modification, scheduling, and activity status.    IVenue, IDataAccess
 Enrollment Module       Handles enrollments and cancellations, checks     Provides: IEnrollment. Requires:
                         capacity and eligibility, and coordinates         IActivity, IPayment,
                         activity confirmation.                            INotification, IDataAccess
 Payment Module          Manages payment methods, payment                  Provides: IPayment. Requires:
                         collection, retries, refunds, and payment         IPaymentProvider, IDataAccess
                         records.
 Deadline Scheduler      Checks enrollment deadlines and initiates the     Requires: IActivity, IEnrollment,
                         necessary closure or cancellation operations.     INotification
 Notification Module     Creates and retrieves notifications about         Provides: INotification.
                         activity and payment status changes.              Requires: IDataAccess
 Data Access Layer       Handles database queries, persistence, and        Provides: IDataAccess.
                         transactions. Supports shared transaction         Requires: SQL Interface
                         boundaries across related business operations
                         to preserve data consistency during enrollment
                         and activity state transitions.
 Payment Integration     Implements the payment-provider interface         Provides: IPaymentProvider.
                         and handles provider-specific operations.         Requires: External Payment API
                                                                           when using a real provider
 PostgreSQL Database     Stores users, venues, courts, activities,         Provides: SQL Interface
                         enrollments, payments, and notifications.
 External Payment        Supports payment method registration,             Provides: External Payment API
 Provider                payment collection, and refunds.

Each component has a defined responsibility and communicates with other components through
interfaces. This helps keep the backend organized and makes individual parts easier to modify and
test without having to change the entire system.

8.3 Architecture Decision Records
The following Architecture Decision Records explain three important decisions we made when
designing LineUp. Each record describes the problem we considered, the solution we chose, the
alternatives, and the trade-offs involved.

ADR-001: Adopt a Layered Modular Monolithic Backend
 Status                    Accepted

 Date                      26 November 2026

 Context                   LineUp has several functional areas, such as authentication, activity
                           management, enrollment, and payments. Although these areas have
                           different responsibilities, many of their operations depend on each other.
                           We needed an architecture that keeps the code organized while remaining
                           realistic for a three-person team with limited development time.

 Decision                  Use a client-server architecture with a layered modular monolithic backend.
                           The backend is divided into functional modules and separates API handling,
                           business logic, and data access within a single application.

 Alternatives considered   Microservices: Would allow modules to be deployed and scaled
                           independently but would introduce additional communication, deployment,
                           and data consistency challenges. Unstructured monolith: Would be simpler
                           to set up initially but could make the code harder to maintain and test as the
                           project grows.

 Consequences              The chosen architecture makes development, deployment, and testing more
                           manageable while keeping responsibilities separated. However, modules
                           cannot be deployed or scaled independently, and we need to maintain clear
                           boundaries between them to avoid excessive coupling.

 Related requirements      NFR-06, NFR-08, NFR-11, NFR-12, NFR-13

ADR-002: Use a Relational Database with Transactional Operations
 Status                    Accepted

 Date                      26 November 2026

 Context                   LineUp manages related data such as users, venues, courts, activities,
                           enrollments, and payments. Multiple players may try to join the same
                           activity at the same time, which could lead to capacity violations or
                           inconsistent records if these operations are not handled correctly.

 Decision                  Use PostgreSQL as the database, SQLAlchemy for database access, and
                           Alembic for schema migrations. Use database constraints, transactions, and
                           locking where necessary to maintain data consistency.

 Alternatives considered   Document-oriented database: Offers flexibility but would require different
                           approaches to managing relationships and maintaining consistency
                           between entities. SQLite: Would simplify local setup but provides less
                           suitable concurrency and locking mechanisms for our multi-user enrollment
                           scenarios.

 Consequences              PostgreSQL allows us to represent relationships between entities and
                           maintain data integrity during concurrent operations. The main trade-off is
                           that we need to manage the database schema, configure a separate
                           database service, and design transactions carefully.

 Related requirements      FR-11, FR-19, FR-20, FR-21, FR-30, NFR-02, NFR-06, NFR-07, NFR-08, NFR-13

ADR-003: Abstract and Simulate the Payment Provider
 Status                    Accepted

 Date                      26 November 2026

 Context                   Payment collection is an important part of LineUp's activity confirmation
                           process. Payments can succeed or fail, and the system needs to handle
                           retries, refunds, and reversals. Integrating a real payment provider would
                           add complexity that is not necessary for demonstrating the core
                           functionality of our prototype.

 Decision                  Define a common payment-provider interface and implement a simulated
                           provider for the prototype. The simulation will allow us to reproduce
                           successful and unsuccessful payment outcomes without processing real
                           financial transactions.

 Alternatives considered   Real payment provider integration: Would make the prototype more
                           realistic but require additional configuration, integration work, and external
                           dependencies. Hard-coded payment simulation: Would be quicker to
                           implement but would couple payment behavior directly to the enrollment
                           and confirmation logic.

 Consequences              The simulated provider allows us to test different payment scenarios in a
                           controlled and repeatable way. Separating the integration from the business
                           logic also makes it easier to introduce a real provider later. However, the
                           simulation does not cover every behavior of a real payment service, so
                           further integration and security testing would be needed before production
                           deployment.

 Related requirements      FR-27–31, FR-37–41, FR-45, FR-46, FR-50–52, NFR-05, NFR-07, NFR-12, NFR-
                           13
```

