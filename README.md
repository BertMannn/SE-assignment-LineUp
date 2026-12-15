# LineUp

LineUp is a DM571/DM889 Software Engineering exam project at the University of Southern Denmark. Players discover and join recreational sports activities published by venue managers.

Players can register, filter activities, select a simulated payment method, track enrollments in **My Games**, cancel eligible enrollments, and read in-app notifications. Seeded venue managers can publish activities and monitor their venue's activities and participant counts. Payment collection starts at the minimum participant threshold for pending activities and on acceptance for joins to already confirmed activities. Charges, refunds, and reversals are simulated.

## Repository

| Path | Purpose |
|---|---|
| `backend/` | FastAPI modular monolith, SQLAlchemy data access, Alembic migrations, and pytest |
| `mobile/` | React Native and TypeScript app on Expo, with client behavior tests |
| `infra/`, `compose.yaml`, `compose.test.yaml` | Caddy HTTPS, local PostgreSQL stack, and isolated PostgreSQL test stack |
| `.github/` | Hosted backend and mobile checks |
| `docs/` | Requirements, architecture, API contracts, and verification records |

## Run the authenticated demo

The commands below use PowerShell on Windows. Use Git, Docker Desktop with Linux containers and Compose v2, Python 3.12 for the certificate probe, Node **22.23.5**, npm **11.17.0**, and an Expo Go device that supports SDK **58** on the host's trusted LAN. Use Git Bash with OpenSSL for the backend checks and the OpenSSL TLS probes. On macOS or Linux, use the same tool versions, `cp` for the template copies, `npm` for `npm.cmd`, and `python3.12` for `py -3.12`. The [toolchain guide](docs/TOOLCHAIN.md) covers exact versions and optional host-side development.

### 1. Configure the local stack

```powershell
git clone https://github.com/BertMannn/SE-assignment-LineUp.git
Set-Location SE-assignment-LineUp
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path mobile/.env)) { Copy-Item mobile/.env.example mobile/.env }
node --version
npm.cmd --version
ipconfig
```

If npm reports a different version, install the pinned release with `npm.cmd install --global npm@11.17.0`. In the ignored root `.env`:

- Generate a local database password with `[guid]::NewGuid().ToString('N')`. Set `POSTGRES_PASSWORD` and uncomment `DATABASE_URL`, replacing `REPLACE_ME` with that same password. Keep the Compose hostname `db` and leave `TEST_DATABASE_URL` unset.
- Set `JWT_SIGNING_SECRET` to a separate key generated locally with `py -3.12 -c "import secrets; print(secrets.token_hex(32))"`. Keep the template issuer and audience. The signing key stays on the server.
- Set `LOCAL_TLS_HOST` to the host's private LAN IPv4 without a scheme or port. In `mobile/.env`, set `EXPO_PUBLIC_API_BASE_URL` to `https://<LOCAL_TLS_HOST>:8443`. This public URL is bundled into the app. For hostname or bind settings, see the [LAN and TLS guide](docs/LOCAL_HTTPS.md#select-the-lan-endpoint-and-start-compose).

### 2. Start the stack and seed managers

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose ps
docker compose exec -T api python -m alembic -c alembic.ini upgrade head
docker compose exec api python -m app.provision_demo
```

Check that `db` and `api` are healthy and Caddy is running. Only Caddy publishes a LAN port. The provisioning command prompts for local 15–128 character passwords for `manager.harbor@example.test` and `manager.meadow@example.test`. Repeated provisioning preserves existing manager passwords and venue assignments. [Provisioning details](docs/DATA_ACCESS_SETUP.md#provision-demonstration-data)

### 3. Trust HTTPS and sign in

Follow the [public CA export and strict HTTPS probe](docs/LOCAL_HTTPS.md#export-the-public-ca-and-verify-from-windows), then the [device trust steps](docs/LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go). In another terminal at the repository root:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
node node_modules/expo/bin/cli start --go --lan
```

Open the Metro QR code in Expo Go and allow local-network access. If Expo Go asks for authentication, use the same Expo account in the CLI and on the device. Restart Metro after changing the API origin and reopen Expo Go after changing certificate trust.

Sign in as `manager.harbor@example.test` with the password you entered. Open **Venue** and check that Harbor Sports Hall and its badminton court load. This checks both login and an authenticated venue request. To exercise the player path, sign out, create a player account, sign in, and register a simulated method under **Account → Payment methods**. A manager can publish an available activity for the player to discover and join. [Mobile behavior](docs/MOBILE_SETUP.md) · [Authentication troubleshooting](docs/DATA_ACCESS_SETUP.md#configure-and-test-authentication)

Use `docker compose down` for ordinary shutdown. It retains the database and CA volumes. Follow the [device trust removal steps](docs/LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go) when retiring the local CA.

## Tests and design references

Run `bash .github/scripts/check-backend.sh` from the root for pytest with disposable PostgreSQL. From `mobile/` run `npm.cmd run typecheck` and `npm.cmd test` after the locked install. See [CI reproduction commands and evidence](docs/TESTING.md#run-the-automated-checks).

- [API contracts and complete error semantics](docs/API_CONTRACTS.md) · [Architecture and ADRs](docs/ARCHITECTURE.md)
- [Requirements and MoSCoW priorities](docs/REQUIREMENTS.md) · [Use cases](docs/USE_CASES.md) · [Implementation traceability](docs/IMPLEMENTATION_PLAN.md)
- [Domain model](docs/DOMAIN_MODEL.md) · [State models](docs/STATE_MODELS.md) · [Database and concurrency design](docs/DATABASE_DESIGN.md)

## Prototype limits

Venue and court data are preconfigured. Public manager registration, pre-enrollment activity editing, and failed-login rate limiting are deferred. The delivery uses local HTTPS and simulated payments. Historical iPhone walkthroughs cover the core journey. Paired Android and iOS runtime verification is partial, first-time usability is unverified, and formal UAT has no recorded results. [Must-have evidence](docs/P901_MUST_VERIFICATION.md) · [Should-have evidence](docs/P906_SHOULD_VERIFICATION.md)
