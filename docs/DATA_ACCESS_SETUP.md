# P2.04 data access and PostgreSQL tests

The synchronous SQLAlchemy engine uses the explicit `postgresql+psycopg` dialect and Read Committed isolation. The coordinating use case owns one session and transaction per phase. It opens them with `with sessions() as session, session.begin():` and passes the same session to collaborating modules. A successful transaction context commits, an exception rolls back, and the session context releases the connection. Create the engine once for its owning process or test scope and dispose it at shutdown. FastAPI's liveness endpoint operates independently of the engine. [Approved database design](DATABASE_DESIGN.md#transaction-ownership-and-operation-boundaries) · [SQLAlchemy transaction contexts](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)

## Run migrations explicitly

With an intended database configured as `DATABASE_URL` in the Compose environment and the local stack running, use `docker compose exec -T api python -m alembic -c alembic.ini upgrade head`. Alembic shares the data access metadata and accepts a caller-supplied connection for programmatic execution. P2.04 verifies the migration environment on PostgreSQL with empty metadata and an empty revision graph. Product migration verification starts when the first product revision is added. [Alembic connection sharing](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands)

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

Probe tables are created and dropped on verified connections. The migration test checks that Alembic leaves the caller's transaction active and that rolling it back leaves the schema empty. The concurrency test uses separate sessions with distinct PostgreSQL backend PIDs. The suite checks `pg_available_extensions` for `btree_gist` without installing the extension. Running the local pytest suite without `--postgres` runs the configuration and API tests and skips the PostgreSQL cases. The foundation CI job uses this test stack with a unique project name, password and token, project-scoped cleanup, and a check for unexpected PostgreSQL skips. [CI checks](CI_CHECKS.md) · [PostgreSQL extension catalog](https://www.postgresql.org/docs/18/view-pg-available-extensions.html)
