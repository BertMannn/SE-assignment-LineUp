# Architecture and ADRs

The React Native client uses the FastAPI REST API. The backend is a layered modular monolith so enrollment, capacity checks, and payment state can share PostgreSQL transactions without distributed coordination.

## Target system and prototype

The target design in report version 15 depicts a hosted HTTPS backend, managed PostgreSQL, and an external payment provider. The prototype runs FastAPI and PostgreSQL on a private Compose network with Caddy as the LAN HTTPS entry point. Expo runs the client on a device. Venue and court data are preconfigured, and an in-process simulator implements the payment provider contract. The simulator handles no real money or card credentials.

| Component | Implemented boundary |
|---|---|
| Mobile application | Displays player and manager workflows and calls the REST API. The server decides authorization and domain state. |
| HTTP API | FastAPI routes and Pydantic request and response models under `backend/app/api/`. They validate input, delegate to services, and translate errors. |
| Authentication and Venue | Account registration, login, current-account checks, venue assignment, and authorized court lookup. |
| Activity and Enrollment | Publication, discovery, venue monitoring, admission, cancellation, and confirmation. Activity owns its confirmation transitions. Enrollment coordinates the shared transaction, including notification writes. |
| Payment and integration | Payment manages methods and transaction outcomes. It receives the concrete Python protocol `IPaymentProvider`, implemented by `SimulatedPaymentProvider` and wired in `backend/app/main.py`. |
| Deadline scheduler and recovery | The scheduler delegates to `EnrollmentRecovery` at startup, periodically, and after commits that signal pending work. Recovery checks deadlines and processes durable charge and adjustment work. |
| Notifications | Confirmation and compensation record notifications through data access in their existing transactions. `Notifications.list` serves the player-owned read. |
| Data access | SQLAlchemy sessions, mappings, and query functions share use-case transaction boundaries. Alembic manages the PostgreSQL schema. |

The report's `IRestAPI` denotes the implemented [HTTP contract](API_CONTRACTS.md). Labels such as `IActivity`, `IEnrollment`, `INotification`, and `IDataAccess` describe conceptual component responsibilities. The implementation uses concrete services and functions at those boundaries. See the [domain model](DOMAIN_MODEL.md), [state models](STATE_MODELS.md), and [database design](DATABASE_DESIGN.md).

## Quality attributes

| Concern | Mechanism and evidence boundary |
|---|---|
| Data integrity (NFR-06–08, NFR-13) | Activity locks, atomic enrollment writes, durable operation identities, and recorded adjustments coordinate concurrent requests and recovery. The [Must-have matrix](P901_MUST_VERIFICATION.md) records the verified scenarios. |
| Security (NFR-01, NFR-04–05, NFR-11) | Local HTTPS, salted password hashes, role and venue checks, and opaque simulated payment references. Failed-login rate limiting (NFR-01) is deferred. |
| Maintainability (NFR-12) | The existing payment provider protocol supports an independent test implementation. [Provider substitution evidence](P906_SHOULD_VERIFICATION.md#nfr-12-provider-substitution) |
| Performance and usability (NFR-02–03, NFR-09–10) | Indexed PostgreSQL queries filter discovery server-side. Expo shares an English UI across platforms. The [Should-have record](P906_SHOULD_VERIFICATION.md) documents the measured local workload, partial paired-device evidence, and unverified first-use result. |

## Architecture decision records

The accepted decisions below are from LineUp report version 15.

```text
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

