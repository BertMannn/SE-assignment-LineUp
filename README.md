# LineUp

LineUp is a mobile app for recreational sports players and venue managers. It is a DM571/DM889 Software Engineering exam prototype at the University of Southern Denmark.

Finding a local game and coordinating sign-ups can take several messages. LineUp gives players one place to find games, join, and track their enrollments. Venue managers can publish activities and see how many players have signed up.

## Run the authenticated demo

These commands use PowerShell on Windows with an iPhone on the same trusted LAN.

- Install [Git](https://git-scm.com/install/) and start [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) with Linux containers and Compose v2. Docker supplies the backend runtime, dependencies, and PostgreSQL.
- Install Node.js **22.23.5** ([Windows x64 installer](https://nodejs.org/dist/v22.23.5/node-v22.23.5-x64.msi) or [other installers](https://nodejs.org/en/blog/release/v22.23.5/)) and use npm **11.17.0**. Check `node --version` and `npm.cmd --version` in the terminal you will use. If npm differs, run `npm.cmd install --global npm@11.17.0`.
- Install [Python 3.12 for Windows](https://www.python.org/downloads/release/python-31210/) for first-time iPhone certificate preparation. The certificate commands use `py -3.12`.
- Install [Expo Go for SDK 58](https://expo.dev/go) on the phone.

OpenSSL is optional for [TLS diagnostics](docs/LOCAL_HTTPS.md#export-the-public-ca-and-verify-from-windows). See the [toolchain guide](docs/TOOLCHAIN.md) for optional host-side development and test tools.

### 1. Configure the local stack

Clone once, or start in your existing checkout.

```powershell
git clone https://github.com/BertMannn/SE-assignment-LineUp.git
Set-Location SE-assignment-LineUp
```

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path mobile/.env)) { Copy-Item mobile/.env.example mobile/.env }
ipconfig
```

In the ignored root `.env`:

- Set `POSTGRES_PASSWORD` to the password already used by the local PostgreSQL volume. For a new volume, generate one with `[guid]::NewGuid().ToString('N')`.
- Uncomment `DATABASE_URL` and replace `REPLACE_ME` in `postgresql+psycopg://lineup:REPLACE_ME@db:5432/lineup` with that same password (URL-encode any reserved characters in the URL). Keep the hostname `db` and leave `TEST_DATABASE_URL` unset.
- Set `JWT_SIGNING_SECRET` to a separate secret. Generate one with `node -e "console.log(require('node:crypto').randomBytes(32).toString('hex'))"` for a new setup. Keep the template issuer and audience and keep the secret server-side.
- Set `LOCAL_TLS_HOST` to the private IPv4 from the active Wi-Fi or Ethernet adapter on the phone's LAN, without a scheme or port. Ignore virtual adapters.

In `mobile/.env`, set `EXPO_PUBLIC_API_BASE_URL` to `https://<LOCAL_TLS_HOST>:8443`, substituting that IPv4. For hostname or bind overrides, see the [LAN guide](docs/LOCAL_HTTPS.md#select-the-lan-endpoint-and-start-compose).

### 2. Start the stack and seed managers

```powershell
docker compose up --build --wait
docker compose exec -T api python -m alembic -c alembic.ini upgrade head
docker compose exec api python -m app.provision_demo
```

Choose local 15–128 character passwords at the Harbor and Meadow manager prompts. Provisioning preserves existing manager passwords and venue assignments. [Provisioning details](docs/DATA_ACCESS_SETUP.md#provision-demonstration-data)

### 3. Trust HTTPS and sign in

Follow the [iPhone certificate setup](docs/LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go). You can normally reuse an already trusted root with the same fingerprint. If iOS still rejects HTTPS, follow the [profile reinstall steps](docs/LOCAL_HTTPS.md#recover-iphone-certificate-trust).

In a second terminal at the repository root:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
if ($LASTEXITCODE -eq 0) { node node_modules/expo/bin/cli start --go --offline }
```

Offline mode avoids Expo service requests. The phone still needs LAN access to Metro and the HTTPS backend. For online startup, use `node node_modules/expo/bin/cli start --go --lan`. Open the Metro QR code in Expo Go and allow local-network access. [Expo startup troubleshooting](docs/MOBILE_SETUP.md#open-in-expo-go)

Sign in as `manager.harbor@example.test` with its local password. Open **Venue** and check that **Harbor Sports Hall** and its badminton court load. This verifies an authenticated database-backed request. **Backend health** checks only HTTPS reachability.

To try the player flow, sign out, select **Create a player account**, then sign in and open **Discover**. To join an activity published by a manager, register a simulated method under **Account → Payment methods**. [Mobile guide](docs/MOBILE_SETUP.md)

### Returning users

With dependencies installed, migrations current, the LAN address unchanged, and the CA trusted, start Docker Desktop and run from the repository root:

```powershell
docker compose up -d --wait
Set-Location mobile
node node_modules/expo/bin/cli start --go --offline
```

Scan the QR code and open **Venue** after signing in. Stop Metro with Ctrl+C and run `docker compose down` from the repository root to stop the stack and retain the database and CA.

## Where next?

| Path | Purpose |
|---|---|
| [mobile/](mobile/) | Expo app and client tests |
| [backend/](backend/) | FastAPI, data access, Alembic migrations, and pytest |
| [infra/](infra/), [compose.yaml](compose.yaml), [compose.test.yaml](compose.test.yaml) | Local HTTPS, demo services, and isolated test database |
| [docs/](docs/), [.github/](.github/) | Design, verification records, and CI checks |

- **Run tests** with `bash .github/scripts/check-backend.sh` from the repository root (Git Bash with OpenSSL on Windows). From `mobile/` after the locked install, run `npm.cmd run typecheck` and `npm.cmd test`. [CI reproduction guide](docs/TESTING.md#run-the-automated-checks)
- **Read the design** in the [requirements](docs/REQUIREMENTS.md), [use cases](docs/USE_CASES.md), [architecture and ADRs](docs/ARCHITECTURE.md), [API contracts](docs/API_CONTRACTS.md), and [implementation plan](docs/IMPLEMENTATION_PLAN.md).
- **Prototype limits** include preconfigured venues and courts, local HTTPS, and simulated payments. Public manager registration, pre-enrollment activity editing, and failed-login rate limiting are deferred. Historical iPhone walkthroughs cover the core journey. Cross-platform device verification is partial, first-time usability is unverified, and formal UAT has no recorded results. [Must-have evidence](docs/P901_MUST_VERIFICATION.md) · [Should-have evidence](docs/P906_SHOULD_VERIFICATION.md)
