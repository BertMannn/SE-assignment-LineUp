# LineUp — Agent Instructions

## Project overview

LineUp is a cross-platform mobile application developed as an exam project for the Software Engineering course at the University of Southern Denmark.

The application connects players with sports activities published by participating venue managers.

## Source of truth

Before implementing a feature, consult the relevant project documentation:

- `docs/PROJECT_CONTEXT.md`
- `docs/REQUIREMENTS.md`
- `docs/ARCHITECTURE.md`
- `docs/BUSINESS_RULES.md`
- `docs/DOMAIN_MODEL.md` — approved conceptual design for Tasks 1.3.1–1.3.2
- `docs/STATE_MODELS.md` — approved lifecycle and business-rule decisions for Task 1.3.2
- `docs/DATABASE_DESIGN.md` — approved logical schema and concurrency design for Tasks 1.3.3–1.3.4
- `docs/API_CONTRACTS.md` — approved REST API contracts for Task 1.4.1
- `docs/USE_CASES.md`
- `docs/IMPLEMENTATION_PLAN.md`
- `docs/TESTING.md`
- `docs/UI_DESIGN.md`

Preserve the original requirement IDs, use case IDs, priorities and architectural decisions.

If the documentation is ambiguous or contradictory, identify the issue before making a decision. Do not silently introduce new requirements or change existing business rules.

## Technology stack

- Mobile application: React Native, Expo and TypeScript.
- Backend: Python and FastAPI.
- Database: PostgreSQL.
- ORM: SQLAlchemy.
- Database migrations: Alembic.
- Local deployment: Docker Compose.
- Backend testing: pytest.

Do not replace these technologies without explicit approval.

## Architectural constraints

- Follow a client–server architecture.
- Implement the backend as a layered modular monolith.
- Keep business logic in the backend.
- Maintain clear responsibilities and dependencies between modules.
- Access persistent data through the data access layer.
- Keep payment processing behind the payment provider interface.
- Use a simulated payment provider for the prototype.
- Do not implement microservices or real financial transactions.

## Implementation workflow

For every development task:

1. Identify the relevant requirements and use cases.
2. Inspect the existing implementation and documentation.
3. Propose a focused implementation plan.
4. Implement only the agreed scope.
5. Add or update relevant tests.
6. Run the applicable tests and checks.
7. Report the changes, test results and remaining limitations.
8. Maintain traceability through focused Git commits, GitHub issues, pull requests, and relevant documentation updates.

Prioritize Must-have requirements before optional functionality.

Do not implement unrelated features, introduce unnecessary dependencies or perform large architectural refactorings without approval.

## Code quality

- Write readable, maintainable and appropriately typed code.
- Use meaningful names and clear module boundaries.
- Apply SOLID principles where appropriate.
- Avoid unnecessary abstractions and premature optimization.
- Use design patterns only when they solve an actual design problem.
- Explain non-obvious business logic and architectural decisions.

## Security and data integrity

- Validate inputs on the backend.
- Enforce authentication and role-based authorization.
- Never trust client-side validation alone.
- Never store plaintext passwords or real payment card information.
- Never commit secrets or credentials.
- Protect enrollment and payment operations against concurrency issues and duplicate execution.
- Preserve consistency between enrollment, activity and payment states.

## Testing

Every implemented business rule should have corresponding tests where applicable.

Prioritize:

- Core use case flows.
- Invalid inputs and unauthorized operations.
- Enrollment capacity and duplicate enrollment prevention.
- Activity lifecycle transitions.
- Payment success, failure and retry scenarios.
- Cancellation and refund rules.
- Database consistency and concurrent operations.

Do not claim that a requirement is implemented or verified unless supported by the actual code and test results.

## Academic context

This is a university exam project.

Prefer solutions that the team can understand, explain, maintain and justify during the examination.

Maintain traceability between requirements, architecture, implementation and testing.

Do not fabricate test results, implementation evidence or completed functionality.

## Collaboration

Preserve existing team members' work. Do not overwrite unrelated changes.

Ask for approval before making significant changes to the agreed architecture, business rules or prototype scope.
