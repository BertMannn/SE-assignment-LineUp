# LineUp

LineUp is a University of Southern Denmark Software Engineering project. It is designed to connect players with sports activities published by participating venue managers.

LineUp includes Expo player registration, login, SecureStore session restoration and role-specific player and manager shells. The backend supports authenticated account lookup and venue selection for managers, alongside a database-independent health endpoint. Activity discovery and publication, enrollment and simulated payments are planned product work. [Project context](docs/PROJECT_CONTEXT.md) · [Requirements](docs/REQUIREMENTS.md) · [Implementation plan](docs/IMPLEMENTATION_PLAN.md)

## Architecture and repository

The React Native and TypeScript client calls a layered FastAPI backend. Synchronous SQLAlchemy and Psycopg 3 provide database access. Docker Compose keeps FastAPI and PostgreSQL on a private network and publishes only Caddy's HTTPS listener, TCP 8443 on the selected LAN address. [Architecture](docs/ARCHITECTURE.md) · [API contracts](docs/API_CONTRACTS.md) · [Database design](docs/DATABASE_DESIGN.md)

| Path | Contents |
|---|---|
| `backend/` | FastAPI, data access, Alembic, dependency pins and pytest suite |
| `mobile/` | Expo app, environment example, npm lockfile and focused tests |
| `infra/Caddyfile` | Local CA and HTTPS reverse proxy |
| `compose.yaml`, `compose.test.yaml` | Development stack and isolated PostgreSQL test stack |
| `.github/` | Foundation workflow and backend check script |
| `docs/` | Specifications, setup guides and verification records |

## Prerequisites

- Git, Windows PowerShell, Docker Desktop with WSL2 and Linux containers, and Docker Compose v2 with `up --wait`. Start Docker Desktop before running Compose.
- Node.js **22.23.5** and npm **11.17.0**. Install that Node patch with your installer or version manager, then install the pinned npm under that Node installation. The app uses Expo SDK **58** (`expo` **58.1.3**), React Native **0.88.2**, React **19.3.0** and TypeScript **6.0.3**.
- For the device check, Expo Go with SDK 58 support and a phone on the same trusted LAN as the host.
- For the documented host TLS probe and public certificate conversion, install host Python **3.12** with the Windows `py` launcher. Compose supplies Python **3.12.16** (`python:3.12.16-slim-trixie`), PostgreSQL **18** (`postgres:18-trixie`, patch updates on pull) and Caddy **2.11.9** (`caddy:2.11.9-alpine`). Host Python packages and a host PostgreSQL server are optional for development.
- Git Bash and OpenSSL are used by the full backend verification script. Git for Windows supplies both. [Toolchain and dependency pins](docs/TOOLCHAIN.md)

On macOS, use Docker Desktop. On Linux, use Docker Engine with the Compose v2 plugin. Use the same Node and npm versions. In a POSIX shell, use `cp` for example files, `npm` for `npm.cmd`, `python3.12` for `py -3.12`, and `export NAME=value` for PowerShell environment assignments. Use the active adapter's network settings on macOS or `ip -4 addr` on Linux to find the LAN IPv4.

## 1. Clone and configure

```powershell
git clone https://github.com/BertMannn/SE-assignment-LineUp.git
Set-Location SE-assignment-LineUp
node --version
npm.cmd install --global npm@11.17.0
npm.cmd --version
docker compose version
py -3.12 --version
Copy-Item .env.example .env
Copy-Item mobile/.env.example mobile/.env
ipconfig
```

Confirm Node reports `v22.23.5` and npm reports `11.17.0`. The two copy commands are for the initial checkout. Keep existing env files when returning to the project.

Select the private IPv4 of the active Wi-Fi or Ethernet adapter on the phone's LAN. In the root `.env`, make these edits:

1. Keep `POSTGRES_DB=lineup`, `POSTGRES_USER=lineup` and `APP_ENV=development`. Generate a local-only password with `[guid]::NewGuid().ToString('N')` and set `POSTGRES_PASSWORD` to it.
2. Uncomment `DATABASE_URL` and replace `REPLACE_ME` with that same password in `postgresql+psycopg://lineup:REPLACE_ME@db:5432/lineup`. The generated hex password needs no URL escaping. Leave `TEST_DATABASE_URL` unset for this stack. The isolated test stack provisions its own values.
3. Set `LOCAL_TLS_HOST` to the selected LAN IPv4 without scheme or port. For a hostname that resolves to the same LAN address on both devices, set `LOCAL_TLS_BIND_IP` to the LAN IPv4 as well. The published port is 8443.

Set `EXPO_PUBLIC_API_BASE_URL` in `mobile/.env` to `https://<LOCAL_TLS_HOST>:8443`, substituting the exact certificate identity. The value is bundled into the app and must contain only the public origin. Store development credentials in the ignored root env file. Compose reads its API settings there. [Compose environment and health checks](docs/LOCAL_COMPOSE.md) · [TLS address selection](docs/LOCAL_HTTPS.md#select-the-lan-endpoint-and-start-compose)

For optional host-side backend development, create a Python environment with `py -3.12 -m venv backend/.venv` and run `backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.in`. On macOS/Linux, use `python3.12 -m venv backend/.venv` and `backend/.venv/bin/python`. The host-side configuration template is `backend/.env.example`. Export values required by the host backend into that process's environment. The Compose hostname `db` is internal to Docker.

## 2. Start the stack and run Alembic

From the repository root:

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose ps
docker compose exec -T api python -m alembic -c alembic.ini upgrade head
```

Check that `db` and `api` are healthy, `caddy` is running and only Caddy has a published port. Alembic uses the development `DATABASE_URL` inside the API container. The initial revision, `0001_identity_venue`, creates `venues`, `users` and `courts`. [Data access and migrations](docs/DATA_ACCESS_SETUP.md#run-migrations-explicitly)

To provision the two fictional venues, their courts and one manager per venue, run the following command and enter a locally chosen 15–128 character password at each hidden prompt.

```powershell
docker compose exec api python -m app.provision_demo
```

Rerunning the command preserves existing manager passwords and venue assignments. [Provisioning behavior](docs/DATA_ACCESS_SETUP.md#provision-demonstration-data)

To enable the authentication API locally, generate a signing key and configure the API container before testing the endpoints. [Authentication configuration and tests](docs/DATA_ACCESS_SETUP.md#configure-and-test-authentication)

After signing in, a seeded manager can use their Bearer token with `GET /api/v1/me/venue` to retrieve their assigned venue and its courts. [Role and venue authorization](docs/DATA_ACCESS_SETUP.md#role-and-venue-authorization)

## 3. Verify and trust local HTTPS

Export only the running Caddy instance's public root. Its private key stays in the Caddy data volume.

```powershell
New-Item -ItemType Directory -Force infra/certs | Out-Null
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt infra/certs/lineup-local-ca.crt
py -3.12 -c "from pathlib import Path; import ssl; p = Path('infra/certs/lineup-local-ca.crt'); p.with_suffix('.cer').write_bytes(ssl.PEM_cert_to_DER_cert(p.read_text()))"
Get-FileHash infra/certs/lineup-local-ca.cer -Algorithm SHA256
```

Run the [strict Python HTTPS probe](docs/LOCAL_HTTPS.md#export-the-public-ca-and-verify-from-windows) with your `LOCAL_TLS_HOST` and exported PEM root. Expect HTTP 200 and exactly `{"status":"ok"}`. The probe validates both the issuer and URL identity. On macOS/Linux use the same Python TLS code with `python3.12` and use `shasum -a 256` or `sha256sum` for the DER file.

Transfer only the `.cer` by a private method you control. Compare the received file's SHA-256 with the host's DER fingerprint **before installation**, using an iPhone Shortcut or a separately returned copy of the received file. In Settings, install the profile from **Profile Downloaded** or **General → VPN & Device Management**, then enable full trust in **General → About → Certificate Trust Settings**. This trusts certificates issued by the CA beyond LineUp. [Fingerprint comparison and device checks](docs/EXPO_HTTPS_VERIFICATION.md#controlled-iphone-check) · [Trust and profile removal](docs/LOCAL_HTTPS.md#prepare-the-iphone-for-expo-go)

## 4. Start Expo Go

In a second terminal at the repository root:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
node node_modules/expo/bin/cli start --go --lan
```

Scan Metro's QR code on the same LAN and allow Expo Go local-network access. If Expo Go requests sign-in, use the same Expo account in Expo Go and Expo CLI. In LineUp, **Backend health** remains available before and after signing in. Tap **Check backend** and expect **Backend is responding.** Fully close and reopen Expo Go after changing certificate trust. Restart Metro and reload LineUp after editing the public origin. [Mobile authentication setup](docs/MOBILE_SETUP.md#mobile-authentication-and-session-storage) · [P3.04 iPhone verification](docs/EXPO_HTTPS_VERIFICATION.md#p304-iphone-authentication-verification)

Metro delivers the development bundle. The health probe is a separate connection to Caddy using certificate-validated HTTPS. P2.07 verified both successful HTTPS and rejection with full trust disabled on an **iPhone 17 with iOS 27.2 and Expo Go 58.0.5**. Android physical-device execution, live redirect behavior and device-side hostname mismatch remain unverified. If Android Expo Go cannot trust the local CA, the approved fallback is an Android development build with debug-only CA trust. That fallback is planned. [Mobile setup](docs/MOBILE_SETUP.md) · [P2.07 evidence](docs/EXPO_HTTPS_VERIFICATION.md#expo-go-evidence)

## 5. Run checks

From the repository root in Git Bash or a POSIX shell:

```bash
bash .github/scripts/check-backend.sh
```

The script provisions isolated PostgreSQL 18 with disposable credentials and a database marker, runs `python -m pytest -W error --postgres --require-postgres -p no:cacheprovider` inside the test container, then removes that project. The suite includes an Alembic `upgrade head` smoke test and a `btree_gist` availability check. A plain host pytest run that skips PostgreSQL is a partial run.

From the repository root in PowerShell:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
git diff --exit-code -- package-lock.json
npm.cmd run typecheck
node node_modules/expo/bin/cli install --check
npm.cmd test
```

Check the focused test totals for zero skips and failures. To verify hosted CI, open the PR's **Checks** tab or **Actions → Foundation checks** on GitHub and confirm both **Backend and PostgreSQL** and **Mobile and Expo** pass. The workflow runs on PRs and pushes to `main`. Physical-device HTTPS verification is manual. [CI checks and reproduction](docs/CI_CHECKS.md) · [Testing specification](docs/TESTING.md)

## Troubleshooting

| Symptom | Check |
|---|---|
| npm engine error | Check `node --version` and `npm.cmd --version` in the same terminal. Switch to the approved versions before retrying `npm ci`. |
| Missing configuration | Check the root `.env` from the directory containing `compose.yaml`. For Expo check `mobile/.env` and restart Metro. A shell variable can override the file. |
| Compose or PostgreSQL startup fails | Confirm Docker is running, run `docker compose config --quiet`, then check `docker compose ps` and `docker compose logs db api caddy`. PostgreSQL reads its initial credentials when the volume is empty. Use the existing volume's credentials if it was initialized earlier. |
| LAN IP changed or Caddy cannot bind | Recheck the active adapter and port 8443. Update the TLS identity or DNS record, the bind IP if set, and the mobile origin. Run `docker compose up -d caddy` and repeat strict HTTPS verification. |
| Phone cannot load Metro | Check the same Wi-Fi, local-network permission, firewall and Wi-Fi client isolation. Keep Metro and Caddy access scoped to the trusted LAN. |
| Metro opens but Backend health fails | Verify the URL identity and full trust. Re-export the root from the running proxy and compare fingerprints. If the CA was replaced, revoke the stale root, install the newly verified root and restart Expo Go. |
| Windows curl reports unknown revocation status | Use the strict Python probe with the public root. Schannel can reject this local CA because revocation status is unavailable. Keep TLS validation enabled. |

## Safe shutdown

Stop Metro with **Ctrl+C**. From the repository root, `docker compose down` stops the stack and retains both named volumes. Deleting `postgres_data` destroys local database data. Deleting `caddy_data` destroys the CA identity and forces a new export, fingerprint check and trust setup. `docker compose down --volumes` deletes both volumes and is reserved for an intentional reset.

When finished with device testing or retiring a CA, turn off full trust for that root under **Certificate Trust Settings** and remove the LineUp profile under **VPN & Device Management**. [Compose shutdown](docs/LOCAL_COMPOSE.md#start-and-verify) · [CA storage and rotation](docs/LOCAL_HTTPS.md#address-changes-and-persistent-storage)
