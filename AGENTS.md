# LineUp agent instructions

LineUp is a University of Southern Denmark DM571/DM889 exam project. The feature set is frozen. Keep submission work focused on documentation, evidence, and reproducibility.

## Source of truth

- [Project context](docs/PROJECT_CONTEXT.md), [requirements](docs/REQUIREMENTS.md), [business rules](docs/BUSINESS_RULES.md), [use cases](docs/USE_CASES.md), and [UI design](docs/UI_DESIGN.md) define scope and behavior.
- [Architecture and ADRs](docs/ARCHITECTURE.md), [domain model](docs/DOMAIN_MODEL.md), [state models](docs/STATE_MODELS.md), [database design](docs/DATABASE_DESIGN.md), and [API contracts](docs/API_CONTRACTS.md) record approved decisions.
- The [implementation plan](docs/IMPLEMENTATION_PLAN.md) and [testing record](docs/TESTING.md) connect tasks, changes, and evidence.

Preserve requirement IDs, use case IDs, priorities, and approved decisions. Surface conflicts before acting. Ask for approval before changing scope, business rules, architecture, or the stack.

## Implementation and verification

- Use React Native, Expo, TypeScript, FastAPI, PostgreSQL, SQLAlchemy, Alembic, Docker Compose, and pytest. Keep the backend a layered modular monolith. Enforce business rules server-side and access persistent data through the data access layer. Use simulated payments through the provider interface.
- Validate inputs, authenticate protected requests, and enforce role and venue authority. Keep secrets out of Git. Store password hashes and opaque simulated payment references. Preserve transaction integrity, idempotency, and consistency across enrollment, activity, and payment.
- For approved development, trace the change to requirements and use cases, inspect the existing design, propose a focused plan, implement the agreed scope, and run relevant tests. Cover business rules, authorization, boundaries, concurrency, and failure recovery where applicable.
- Prefer readable code and comments that explain invariants or trade-offs. Keep changesets focused. Preserve team contributions, historical verification, and contributor attribution. Report the checks actually performed and any limitations.

## Git and report evidence

Use an imperative, capitalized commit subject without a trailing period. Aim for 50 characters in the subject and 72 per body line. Add a body when the rationale needs explanation. Keep PR descriptions focused on intended behavior, motivation or requirement IDs, actual testing, and material decisions or uncertainties. Retain the issue, task, and PR links that support traceability.

Distinguish observed results, historical results, and open verification gaps. Report AI assistance and human verification accurately. Keep the project explainable from the repository and report.
