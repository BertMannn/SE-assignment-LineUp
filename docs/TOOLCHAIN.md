# P2.01 toolchain and repository layout

Recorded on 3 December 2026 for [P2.01](IMPLEMENTATION_PLAN.md#phase-2--application-foundation). This scaffold supports ADR-001–003 and enables later verification of NFR-04 and NFR-09. It introduces no functional use cases.

## Runtime versions

| Tool | Project choice and verification |
|---|---|
| Python | Target 3.12. Verified CPython 3.12.3 with virtual environment pip 24.0 on Windows and CPython 3.12.3 on WSL Ubuntu. |
| PostgreSQL | Target major 18 for Compose and CI. The installed Windows `postgres` and `psql` binaries both report 18.2. |
| Node.js and npm | Pin Node.js 22.23.5 LTS and npm 11.17.0 for mobile. The host PATH originally resolved Node 22.13.1. Mobile checks used the checksum-verified 22.23.5 Windows binary with npm 11.17.0. |
| Docker and WSL | Docker Desktop 4.38.0, Docker CLI and engine 27.5.1, Compose v2.32.4-desktop.1, and WSL 2.4.11.0 with kernel 5.15.167.4-1. Ubuntu and docker-desktop both run in WSL 2 mode. |
| Editor and shell | VS Code 1.147.0 x64, Windows PowerShell 5.1.26100.10068, and Git 2.46.2.windows.1. |

## Backend dependencies

| Runtime | Version | Development and test | Version |
|---|---|---|---|
| FastAPI | 0.165.1 | pytest | 9.2.0 |
| Uvicorn | 0.55.0 | HTTPX | 0.29.0 |
| Pydantic | 2.14.4 | | |
| SQLAlchemy | 2.0.58 | | |
| Psycopg with binary extra | 3.3.9 | | |
| Alembic | 1.20.1 | | |
| Argon2-cffi | 25.1.0 | | |
| PyJWT | 2.15.1 | | |
| email-validator | 2.4.0 | | |

`backend/requirements.in` lists runtime dependencies, and `backend/requirements-dev.in` includes those pins and the test dependencies. Both installs use the same `backend/constraints.txt` resolution. FastAPI selected Starlette 1.10.0 as a transitive dependency. SQLAlchemy uses the explicit `postgresql+psycopg` dialect. The Psycopg binary extra supplies the driver and its native client libraries for the verified platforms. [FastAPI version guidance](https://fastapi.tiangolo.com/deployment/versions/) · [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#psycopg) · [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html) · [pip constraints](https://pip.pypa.io/en/stable/user_guide/#constraints-files)

P3.01 adds Argon2-cffi and pins its bindings at `26.2.0`, CFFI at `2.1.1` and pycparser at `3.12` in the shared constraints. [Password hashing and provisioning](DATA_ACCESS_SETUP.md#provision-demonstration-data)

P3.02 uses PyJWT without optional extras for HS256, which needs no additional runtime dependency on Python 3.12. The syntax-only email checks use email-validator with its required `dnspython==2.9.2` and existing `idna==3.20` pins. [Authentication setup](DATA_ACCESS_SETUP.md#configure-and-test-authentication) · [PyJWT package](https://pypi.org/project/PyJWT/2.15.1/) · [Email validator package](https://pypi.org/project/email-validator/2.4.0/)

## Mobile dependencies

| Stable Expo SDK | Expo package | Minimum Node on the 22 line | Pinned Node | React Native | React | TypeScript | React types |
|---|---|---|---|---|---|---|---|
| 58 | 58.1.3 | 22.13.x | 22.23.5 | 0.88.2 | 19.3.0 | 6.0.3 | 19.3.0 |

Expo's SDK matrix specifies React Native 0.88, React 19.3.0, iOS 16.4 or newer, and Android 7 or newer. P2.01 established the dependency baseline from Expo's SDK 58 TypeScript template. The P5.01 maintenance update aligns the Expo and React Native patches with the SDK 58 compatibility check. Node 22.23.5 is a released LTS patch on the supported Node line. [Expo SDK matrix](https://docs.expo.dev/versions/v58.0.0/#each-expo-sdk-version-depends-on-a-react-native-version) · [SDK 58 TypeScript template](https://github.com/expo/expo/blob/sdk-58/templates/expo-template-blank-typescript/package.json) · [Node.js 22.23.5 release](https://nodejs.org/en/blog/release/v22.23.5/)

The demo iPhone's owner reported iOS 27.2 and Expo Go 58.0.5. The App Store version history identifies that build as supporting SDK 58. Those versions match the published requirements. P2.05 verified LineUp launch and navigation, and P2.07 verified trusted HTTPS on the iPhone 17. Android remains supported by the selected SDK, with physical-device verification pending. [P2.05 device evidence](MOBILE_SETUP.md#physical-device-evidence) · [P2.07 device evidence](EXPO_HTTPS_VERIFICATION.md#expo-go-evidence) · [Expo Go on the App Store](https://apps.apple.com/dk/app/expo-go/id982107779)

## Reproduce the dependency checks

P3.04 added Expo SDK 58's SecureStore package at 58.0.3. The P5.01 maintenance update pins it to 58.0.4. Expo Go includes the native module. The standalone config plugin keeps the Android backup exclusion and opts out of the Face ID permission prompt. The P3.04 iPhone run verified restoration after an Expo Go 58.0.5 restart. [Expo SDK 58 SecureStore](https://docs.expo.dev/versions/v58.0.0/sdk/securestore/) · [P3.04 physical-device evidence](EXPO_HTTPS_VERIFICATION.md#p304-device-evidence)

P7.06 pins `expo-crypto` at 58.0.9 for native UUIDv4 generation through `randomUUID()`. Expo Go includes the module for SDK 58. [Expo SDK 58 Crypto](https://docs.expo.dev/versions/v58.0.0/sdk/crypto/#cryptorandomuuid)

From the repository root in PowerShell, with Python 3.12, Node.js 22.23.5 and npm 11.17.0 available:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend/requirements-dev.in
.\.venv\Scripts\python.exe -m pip check

Push-Location mobile
npm.cmd ci --engine-strict
npm.cmd ls --depth=0
npm.cmd exec -- expo install --check
Pop-Location
```

Use `backend/requirements.in` for a runtime-only install. The examples at the root and in `backend/` and `mobile/` describe local configuration. In `mobile/.env.example`, the public HTTPS origin must match the LAN hostname or IP in Caddy's certificate. A local CA and device trust are covered by P2.06 and P2.07.

## Verification results

| P2.01 check | Result |
|---|---|
| Resolve the Python stack together | Passed. Fresh runtime-and-test installs passed `pip check` on Windows and WSL Ubuntu. A separate fresh Windows runtime-only install also passed. The Windows dependency smoke exercised imports, an in-process HTTPX ASGI request, and the SQLAlchemy Psycopg dialect without opening a database connection. |
| Reproduce the mobile dependency install | Passed. With an empty npm cache, `npm ci` installed 472 packages and left `package-lock.json` unchanged. The top-level installed versions matched the manifest, and Expo reported that the dependencies were up to date. All 492 lockfile package entries have public npm registry URLs and integrity hashes. |
| Validate compatibility for the demo environment | Passed at the version level. The reported iPhone OS and Expo Go build match the published SDK 58 requirements. P2.05 owns launching LineUp on the device. P2.07 owns verification of trusted HTTPS. |
| Verify placeholder and ignore behavior | Passed. Git includes all three `.env.example` files. `git check-ignore` matched representative local env files, certificates, private keys, Python virtual environments and caches, Node dependencies, and Expo and build outputs. |

The initial FastAPI `TestClient` smoke passed with a Starlette deprecation warning about its HTTPX integration. The direct HTTPX `ASGITransport` smoke passed with warnings treated as errors. [HTTPX ASGI transport](https://www.python-httpx.org/advanced/transports/#asgi-transport)
