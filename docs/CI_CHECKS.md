# Foundation checks

The **Foundation checks** workflow runs for pull requests and pushes to `main`. Its independent backend and mobile jobs run on GitHub-hosted Ubuntu 24.04 runners with read-only repository access. Open the **Checks** tab of a pull request or select the run under **Actions → Foundation checks** to see which step failed.

Hosted verification requires a GitHub Actions run from a fresh checkout. Local results verify the commands and workflow syntax. Both jobs passed on the P2.08 pull request and again after its merge into `main`. [PR run 47263521291](https://github.com/BertMannn/SE-assignment-LineUp/actions/runs/47263521291) · [Main run 47263669356](https://github.com/BertMannn/SE-assignment-LineUp/actions/runs/47263669356)

The workflow pins `actions/checkout` v7.0.1 and `actions/setup-node` v7.2.0 to their release commit SHAs. Both releases use the action runner's Node 24 runtime. Setup Node installs the project's Node 22.23.5 from `mobile/.node-version`, and the workflow installs npm 11.17.0 from the version declared in `mobile/package.json`. Dependency caching is disabled. [Checkout release](https://github.com/actions/checkout/releases/tag/v7.0.1) · [Setup Node release](https://github.com/actions/setup-node/releases/tag/v7.2.0) · [GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

## Reproduce the backend job

From the repository root, use Bash with Docker Compose v2 and OpenSSL available. On Windows, use Git Bash with Docker Desktop running.

```bash
bash .github/scripts/check-backend.sh
```

The script builds the existing test image with Python 3.12.16 and the pinned backend dependencies. It starts PostgreSQL 18 in a unique Compose project with temporary storage, an internal network and no published ports. It generates a password and a database marker for each run, masks both on GitHub Actions, and bypasses the repository's local `.env`. The test fixture verifies the marker before preparing the database. The script tears down the isolated project and its test image after the checks.

The full pytest suite runs with warnings treated as errors. A missing PostgreSQL test selection, skipped collection or skipped PostgreSQL test fails the job. The integration suite verifies the identity, venue and Activity revisions on PostgreSQL 18, including repeated upgrade, downgrade, re-upgrade, metadata checks and transaction rollback. It checks demo provisioning, `btree_gist` availability, and the same-court exclusion with direct writes, updates and independent concurrent transactions. Unit tests cover participant limits, price and Copenhagen DST validation. [Data access setup](DATA_ACCESS_SETUP.md#activity-schedule-storage)

Final local P4.01 verification passed 311 backend tests, including 144 PostgreSQL cases, with zero skips. The P3.04 baseline passed 175 backend tests, including 103 PostgreSQL cases. The frozen mobile install, TypeScript, Expo compatibility and all 38 mobile tests also passed.

Final local P4.02 verification passed 397 backend tests, including 218 PostgreSQL cases, with zero skips. The publication tests cover the HTTP contract, current venue authority, court-first and UUID-ordered locking, concurrent requests, partial expiry, atomic rollback, and retries. The frozen mobile install, TypeScript, Expo compatibility and all 38 mobile tests passed again. [Publication setup](DATA_ACCESS_SETUP.md#publish-an-activity)

Final local P5.01 verification passed 437 backend tests, including 245 PostgreSQL cases, with warnings treated as errors and zero skips. The suite covers P4 publication regressions, the availability migration round trip and metadata check, database integrity rules, concurrent duplicate held-insert rejection, capacity and deadline boundaries, and read-only availability. Two unit cases verify that the batch read rejects naive reference times before querying. Fresh pinned runtime and test dependency installs passed `pip check`. A disposable runtime excluded the test dependencies and returned HTTP 200 from live `GET /health`. [P5.01 traceability](TESTING.md#p501-availability-data)

At the original P5.01 final review, the frozen mobile install, TypeScript check, and all 61 mobile tests passed with zero skips. The online Expo compatibility check exited with status 1. Its SDK 58 compatibility data expected `expo` `~58.1.2`, `expo-secure-store` `~58.0.4`, and `react-native` `0.88.2`. The installed versions satisfied the dependency ranges bundled with Expo `58.1.1`. The P5.01 pull request's Mobile and Expo job reproduced the online failure with the original lockfile.

The maintenance follow-up pins Expo `58.1.2`, SecureStore `58.0.4`, and React Native `0.88.2`. It keeps React and the existing Node.js and npm pins. The lockfile updates the Expo CLI, Metro, router server, log box, Babel preset and file system packages required by the Expo patch, along with the required React Native `0.88.2` packages. Expo's prebuild configuration still requires its own `@react-native/normalize-colors` `0.88.1` copy. [Toolchain versions](TOOLCHAIN.md#mobile-dependencies)

The maintenance verification passed `npm ci --engine-strict`, TypeScript, the online Expo compatibility check, the installed peer dependency check, and all 61 mobile tests with zero skips. The Metro exports produced Hermes bundles for iOS and Android. The PostgreSQL-backed CI suite passed all 437 tests, including 245 integration cases, with warnings treated as errors and zero skips. The mobile audit returned the same three moderate entries on the `@expo/fingerprint` and `minimatch` dependency path as the original lockfile. [Audit evidence](#mobile-dependency-audit)

Final local P5.02 verification passed 467 backend tests, including 273 PostgreSQL cases, with warnings treated as errors and zero skips. The 28 added PostgreSQL cases and two unit tests cover the discovery contract and read consistency, including rejection of repeated sport filters. Fresh pinned backend installs passed `pip check`, and the disposable runtime excluded test dependencies and returned HTTP 200 with `{"status":"ok"}` from `GET /health`. The frozen mobile install, TypeScript, the exact online Expo compatibility check, and all 61 mobile tests passed with zero skips. [P5.02 evidence](TESTING.md#p502-discovery-contract)

Local P5.03 verification passed 467 backend tests, including 273 PostgreSQL cases, with warnings treated as errors and zero skips. The frozen mobile install, TypeScript, and exact online Expo compatibility check passed. All 75 mobile tests passed with zero skips, including 14 discovery cases. Both iOS and Android Metro exports produced Hermes bundles. The operator recorded physical iPhone discovery and refreshed availability evidence on 11 December 2026. [P5.03 test evidence](TESTING.md#p503-mobile-discovery) · [iPhone observations](EXPO_HTTPS_VERIFICATION.md#p503-operator-observations-on-11-december-2026)

## Reproduce the mobile job

With the project's pinned Node.js and npm versions active, run these checks from the repository root in PowerShell.

```powershell
Set-Location mobile
$env:CI = 'true'
$env:EXPO_NO_TELEMETRY = '1'
$env:EXPO_NO_DOTENV = '1'
npm ci --engine-strict
git diff --exit-code -- package-lock.json
npm run typecheck
node node_modules/expo/bin/cli install --check
npm test
```

The mobile job checks the locked installation, TypeScript, Expo package compatibility and the focused tests. It uses the same test files as `npm test` and fails when the Node test summary reports no passing tests, skipped tests or TODO tests. When reproducing locally with `npm test`, check the printed totals as well as the process exit code. Physical-device execution and trusted HTTPS are verified manually using the [Expo HTTPS verification record](EXPO_HTTPS_VERIFICATION.md).

## Mobile dependency audit

The P2.08 review found three moderate npm entries on one dependency path, `expo@58.1.1 → @expo/fingerprint@0.22.0 → minimatch@10.2.6`. The two advisories are in `minimatch`. Version 11.0.1 fixes glob expansion amplification, and version 11.0.8 fixes incorrect escaping and includes both fixes. The Expo fingerprint package asks for `^10.2.6`, so 11.0.8 is outside its supported range. npm's proposed `expo@52.0.49` downgrade is outside LineUp's approved SDK 58 baseline. [Glob amplification advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249) · [Escaping advisory](https://github.com/advisories/GHSA-c859-jr93-m5j4)

The reviewed dependency path is for host-side fingerprinting. Its matchers use the default optimization level 1, below the level required for the amplification issue, and the fingerprint package has no `minimatch.escape()` call. LineUp's mobile code does not invoke fingerprinting. The review found no immediate exposure in the current Expo Go or CI checks and retained the approved lockfile.

The P7.05 mobile maintenance update pins Expo `58.1.3` after the hosted compatibility check expected `~58.1.3`. The online check requires only that direct dependency change. The lockfile updates the Expo packages required by the patch and the Metro `0.88.2` package family. The before-and-after npm audits both report three moderate entries on the Expo → `@expo/fingerprint@0.22.0` → `minimatch@10.2.6` path and zero high or critical entries. The suggested Expo `52.0.49` downgrade remains outside SDK 58. [Toolchain versions](TOOLCHAIN.md#mobile-dependencies)
