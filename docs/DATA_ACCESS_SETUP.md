# Data access and PostgreSQL tests

The synchronous SQLAlchemy engine uses the explicit `postgresql+psycopg` dialect and Read Committed isolation. The coordinating use case owns one session and transaction per phase. It opens them with `with sessions() as session, session.begin():` and passes the same session to collaborating modules. A successful transaction context commits, an exception rolls back, and the session context releases the connection. Create the engine once for its owning process or test scope and dispose it at shutdown. FastAPI's liveness endpoint operates independently of the engine. [Approved database design](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [SQLAlchemy transaction contexts](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)

## Run migrations explicitly

With the development database configured as `DATABASE_URL` in Compose and the local stack running, apply the migration and inspect the current revision.

```powershell
docker compose exec -T api python -m alembic -c alembic.ini upgrade head
docker compose exec -T api python -m alembic -c alembic.ini current
```

Revision `0001_identity_venue` is the first product migration. Upgrading again at head is safe. Run downgrade and re-upgrade checks through the disposable test suite below. Downgrading this revision drops the identity and venue tables and their data. Alembic shares the data access metadata and accepts a caller-supplied connection. Application startup does not run schema operations. [Alembic connection sharing](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)

## Identity and venue schema

| Table | Columns beyond the UUID primary key | Integrity |
|---|---|---|
| `venues` | `name`, `location`, optional `contact_information`, `supported_sports` | Required name and location. Supported sports are a required PostgreSQL text array with an empty default. |
| `users` | `email`, `password_hash`, `role`, optional `authorized_venue_id` | Canonical email is required and unique. Password hash and role are required. The role and assignment check permits a player with no venue or a manager with one venue. A restrictive foreign key enforces the venue reference. |
| `courts` | `venue_id`, `label`, `kind`, optional `sport_type`, optional `participant_capacity` | Required venue, label and kind. The venue foreign key restricts deletion, and `ix_courts_venue_id` supports venue lookups. Kind is `court` or `field`, and descriptive capacity must be positive when supplied. |

The approved contracts specify trimming and lowercasing emails without prescribing whitespace characters or locale. P3.01 removes leading and trailing Unicode White_Space characters, then uses PostgreSQL 18's `pg_unicode_fast` collation for Unicode lowercase on UTF-8. The reusable `normalize_email` helper and the database check evaluate the same expression. Equality and uniqueness use the deterministic `C` collation, so differently composed Unicode strings can remain distinct. The expression performs only trimming and lowercasing. The development and CI Compose files use the same PostgreSQL 18 image. Email syntax validation belongs to the registration flow. [PostgreSQL collation support](https://www.postgresql.org/docs/18/collation.html) · [Approved API contracts](API_CONTRACTS.md)

P3.01 provides partial implementation and supporting evidence for FR-01, FR-03–04, NFR-04, NFR-11, UC-02–03, UC-05 and ADR-002. Its verification covers persistence, hashing and provisioning. Registration, login, account and venue endpoints, authorization checks and mobile authentication over HTTPS are covered by later tasks. [Implementation plan](IMPLEMENTATION_PLAN.md#phase-3--authentication-and-authorization)

## Provision demonstration data

After upgrading a local development database, run the command in an interactive terminal. The Compose API service must use `APP_ENV=development` and a development `DATABASE_URL`.

```powershell
docker compose exec api python -m app.provision_demo
```

On a host with the backend dependencies installed, run `python -m app.provision_demo` from `backend/` with the same environment variables. In `APP_ENV=test`, the command instead requires an already-migrated `TEST_DATABASE_URL` and the matching `LINEUP_TEST_DB_TOKEN`. It uses the same database authorization guard as pytest. The integration suite sets up this target and exercises the command with generated passwords.

Enter a locally chosen password for each of `manager.harbor@example.test` and `manager.meadow@example.test` at the hidden prompts. Use 15–128 Unicode characters, with spaces preserved. A missing or invalid password aborts the run. The command accepts no arguments and aborts if the terminal cannot hide input. It runs only when invoked explicitly.

The demo contains Harbor Sports Hall and its badminton court, and Meadow Sports Ground and its football field. The command derives fixed UUIDs from a demo namespace, facility slugs and entity names. One transaction creates missing records and serializes repeated runs. At a reserved UUID, an existing venue must match the seed name and location, and an existing court must match the seed venue, label and kind. Existing contact details, sports and descriptive capacity are preserved. An existing manager must match the seed UUID, email, role and venue. The command reports how many managers it created. New valid passwords supplied for existing matching managers are ignored, even when they differ from the original credentials. Identity or assignment conflicts abort the whole transaction.

The Authentication Module uses `argon2-cffi==25.1.0`, a maintained Python 3.12-compatible Argon2 wrapper with binary bindings. The explicit Argon2id parameters are 19,456 KiB (19 MiB), two iterations and one lane, with a random 16-byte salt per hash and a 32-byte output. These parameters meet OWASP's minimum Argon2id profile while limiting memory per hash in local development and CI. The runtime manifest pins the wrapper and the shared constraints pin its transitive dependencies. [Argon2 implementation](https://pypi.org/project/argon2-cffi/25.1.0/) · [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

## Run the PostgreSQL integration suite

Use the standalone test Compose file from the repository root in PowerShell. Generate a fresh test password and a separate authorization token for each run. The temporary PostgreSQL 18 cluster runs on an internal network and stores its files in tmpfs. The test image installs the pinned test dependencies in a dedicated build target. The regular API image uses the runtime target.

```powershell
$lineupProject = "lineup-test-$([guid]::NewGuid().ToString('N').Substring(0, 12))"
$env:LINEUP_TEST_DB_PASSWORD = [guid]::NewGuid().ToString('N')
$env:LINEUP_TEST_DB_TOKEN = [guid]::NewGuid().ToString('N')
try {
    docker compose -f compose.test.yaml -p $lineupProject config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Test Compose configuration failed' }
    docker compose -f compose.test.yaml -p $lineupProject run --build --rm tests
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL test suite failed' }
} finally {
    docker compose -f compose.test.yaml -p $lineupProject down
    Remove-Item Env:LINEUP_TEST_DB_PASSWORD, Env:LINEUP_TEST_DB_TOKEN
}
```

The PostgreSQL image writes the run-specific marker as a database comment during fresh cluster initialization. The fixture requires an explicit `TEST_DATABASE_URL` and checks the matched marker and major version on every acquired connection. If `DATABASE_URL` is also present, the fixture reads the marker from the database it reaches and rejects matching or unverifiable targets. These checks cover aliases to the same database. The test password is separate from the marker. [PostgreSQL database comments](https://www.postgresql.org/docs/18/sql-comment.html)

Probe tables and migration tests use verified connections. The migration test upgrades a fresh database, repeats the upgrade, downgrades and re-upgrades. It checks that Alembic leaves the caller's transaction active and that rollback leaves the schema empty. The suite also runs Alembic's metadata check, exercises the product constraints directly and uses a separate committed test schema lifecycle for provisioning. The foundation concurrency test uses separate sessions with distinct PostgreSQL backend PIDs. The suite checks `pg_available_extensions` for `btree_gist` without installing the extension. Running pytest without `--postgres` skips the PostgreSQL cases. CI uses this test stack with a unique project name, password and token, project-scoped cleanup, and a check for unexpected PostgreSQL skips. [CI checks](CI_CHECKS.md) · [PostgreSQL extension catalog](https://www.postgresql.org/docs/18/view-pg-available-extensions.html)
