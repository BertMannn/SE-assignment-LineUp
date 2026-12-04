# P2.03 local Compose setup

The Compose stack runs the FastAPI process and PostgreSQL for local development. It supports ADR-001 and ADR-002 and provides the infrastructure for later NFR-06–08 verification.

## Start and verify

From the repository root in PowerShell, create the ignored root `.env` from the example if needed. Set `POSTGRES_PASSWORD` to a local-only password and configure `LOCAL_TLS_HOST` using the [local HTTPS guide](LOCAL_HTTPS.md) before running Compose. The API defaults to `APP_ENV=development`. Assign `DATABASE_URL` and `TEST_DATABASE_URL` in the same file when needed, using the Compose hostname `db` and URL-encoding reserved characters in credentials. The database container initializes the database named by `POSTGRES_DB`. Use a separate disposable database when adding integration tests.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Set POSTGRES_PASSWORD and LOCAL_TLS_HOST in .env before continuing.
docker compose config --quiet
docker compose up --build --wait
docker compose ps
docker compose exec api python -c "from urllib.request import urlopen; response = urlopen('http://127.0.0.1:8000/health', timeout=2); print(response.status, response.read().decode())"
```

The expected probe output is `200 {"status":"ok"}`. Compose waits for PostgreSQL to answer an authenticated query over TCP against the configured database before starting the API. The probe reads the password from the container environment. The API's own health check calls `GET /health` inside the container and checks the exact response independently of PostgreSQL. The API and database use a private bridge, with ports 8000 and 5432 available inside Docker and no host port mappings. Caddy handles the LAN HTTPS listener described in the [local HTTPS guide](LOCAL_HTTPS.md). [Compose startup ordering](https://docs.docker.com/compose/how-tos/startup-order/) · [Internal Compose networks](https://docs.docker.com/reference/compose-file/networks/#internal)

The API base tag `python:3.12.16-slim-trixie` fixes the Python patch version and Debian release. The API build uses the pinned runtime requirements. The database tag `postgres:18-trixie` fixes PostgreSQL major 18 and Debian Trixie while allowing PostgreSQL patch updates on a pull. The project-scoped `postgres_data` volume mounts at `/var/lib/postgresql` because the official PostgreSQL 18 image stores its cluster under `/var/lib/postgresql/18/docker`. PostgreSQL applies the initial user, password, and database settings when it first initializes an empty volume. [Official PostgreSQL image documentation](https://github.com/docker-library/docs/blob/master/postgres/README.md#pgdata)

For ordinary shutdown, `docker compose down` removes the containers and retains the database and Caddy CA volumes. Adding `--volumes` deletes both volumes and the data stored in them. [Compose shutdown options](https://docs.docker.com/reference/cli/docker/compose/down/)
