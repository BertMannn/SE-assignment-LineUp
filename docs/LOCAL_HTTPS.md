# Local HTTPS

The official `caddy:2.11.9-alpine` image pins the Caddy patch version and runs as a Linux container on Docker Desktop. Caddy issues a certificate for `LOCAL_TLS_HOST` from its internal CA and forwards request paths to `api:8000`. Only Caddy joins both the ingress bridge and the internal backend bridge. Only TCP 8443 on the selected Windows LAN address is published. Caddy accepts HTTPS on container port 443, with HTTP redirects and the admin listener disabled. [Official Caddy image](https://hub.docker.com/_/caddy) · [Caddy local HTTPS](https://caddyserver.com/docs/automatic-https#local-https) · [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/)

## Select the LAN endpoint and start Compose

1. Run `ipconfig` on Windows. Use the private IPv4 from the active Wi-Fi or Ethernet adapter that shares the iPhone's LAN. Virtual adapters, loopback addresses, and wildcard addresses are unsuitable for the phone.
2. In the ignored root `.env`, set `LOCAL_TLS_HOST` to that IPv4 address, with no scheme, port, or path. If you have a hostname that resolves to the same address on both devices, use it as `LOCAL_TLS_HOST` and set `LOCAL_TLS_BIND_IP` to the Windows LAN IPv4. An empty bind override uses `LOCAL_TLS_HOST`, and Compose rejects an empty TLS host. Use a specific LAN address for the bind. Configure the database and JWT settings in the [README](../README.md#1-configure-the-local-stack).
3. If Windows blocks access from the phone, check Windows Defender Firewall and the Wi-Fi network profile. Use a trusted private network and, if a rule is needed, scope inbound TCP 8443 to the selected local address, Private profile, and the phone or local subnet. Check for Wi-Fi client isolation if both devices are connected but cannot reach one another. Keep the port local to the LAN and avoid router port forwarding. [Docker Desktop firewall behavior](https://docs.docker.com/desktop/features/networking/#firewalls-and-endpoint-protection)

Start and migrate the stack using the [README](../README.md#2-start-the-stack-and-seed-managers). Compose waits for an authenticated PostgreSQL TCP probe before starting the API. The API container health check is a separate liveness probe. Neither the API nor PostgreSQL has a host port mapping.

For Caddy configuration and API-container liveness diagnostics, run:

```powershell
docker compose config --quiet
docker compose ps
docker compose exec -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose exec -T api python -c "from urllib.request import urlopen; response = urlopen('http://127.0.0.1:8000/health', timeout=2); print(response.status, response.read().decode())"
```

## Export the public CA

Copy the one public root certificate into the Git-ignored certificate directory. The private key remains in Caddy's `/data` volume.

```powershell
New-Item -ItemType Directory -Force infra/certs | Out-Null
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt infra/certs/lineup-local-ca.crt
```

## Export the public CA and verify from Windows

Use the [exported public CA](#export-the-public-ca) for the optional Windows probe.

Replace the values below with the certificate identity and Windows LAN IPv4 from the setup. Run the request with the project's Python 3.12. It loads the exported CA for this request and verifies the URL identity. Expect HTTP 200 and exactly `{"status":"ok"}`. For a DNS name, ensure it resolves to the LAN address on Windows.

```powershell
$lineupTlsHost = '<LOCAL_TLS_HOST>'
$lineupLanIp = '<Windows LAN IPv4>'
$lineupCa = (Resolve-Path infra/certs/lineup-local-ca.crt).Path
@'
import ssl
import sys
from urllib.request import build_opener, HTTPSHandler, ProxyHandler

host, public_ca = sys.argv[1:]
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
tls.load_verify_locations(cafile=public_ca)
client = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
with client.open(f"https://{host}:8443/health", timeout=10) as response:
    body = response.read()
    if response.status != 200 or body != b'{"status":"ok"}':
        raise SystemExit("Unexpected health response")
    print(response.status, body.decode())
'@ | py -3.12 - $lineupTlsHost $lineupCa
```

Windows' bundled `curl.exe` uses Schannel and can report `the revocation status is unknown` for this local CA, even with the public root supplied. Use the Python check above for the local stack. It validates the chain and hostname with the exported root. [curl TLS backends and certificate verification](https://curl.se/docs/sslcerts.html)

The next two checks connect to the same socket and send the configured SNI. Use OpenSSL from Git for Windows or a local OpenSSL 3 installation. The first disables the CLI's CA sources for this test and must fail due to the untrusted issuer. The second explicitly trusts Caddy's root but verifies a different hostname and must fail with `hostname mismatch`. A timeout, DNS error, or connection refusal does not establish certificate rejection. [OpenSSL s_client verification options](https://docs.openssl.org/3.5/man1/openssl-s_client/)

```powershell
$lineupOpenSsl = 'C:/Program Files/Git/usr/bin/openssl.exe'
'' | & $lineupOpenSsl s_client -connect "${lineupLanIp}:8443" -servername $lineupTlsHost -no-CAfile -no-CApath -no-CAstore -verify_return_error
'' | & $lineupOpenSsl s_client -connect "${lineupLanIp}:8443" -servername $lineupTlsHost -CAfile $lineupCa -verify_return_error -verify_hostname wrong.lineup.example.invalid
```

## Prepare the iPhone for Expo Go

1. [Export the public root](#export-the-public-ca), convert it to DER, and compute its fingerprint. Run these commands from the repository root in PowerShell:

   ```powershell
   py -3.12 -c "from pathlib import Path; import ssl; p = Path('infra/certs/lineup-local-ca.crt'); p.with_suffix('.cer').write_bytes(ssl.PEM_cert_to_DER_cert(p.read_text()))"
   Get-FileHash infra/certs/lineup-local-ca.cer -Algorithm SHA256
   ```

   An existing trusted profile can normally be reused if its root fingerprint matches. For a new installation, transfer only the public `.cer` using a private method you control. Compare the transferred file's SHA-256 with the host's DER fingerprint before installation. [Fingerprint comparison](EXPO_HTTPS_VERIFICATION.md#controlled-iphone-check)
2. On the iPhone, open the certificate. Open **Profile Downloaded** in Settings or select the downloaded profile under **Settings → General → VPN & Device Management**. Tap **Install** and follow the prompts. Then go to **Settings → General → About → Certificate Trust Settings** and enable full trust for the imported root.
3. Reopen Expo Go after changing certificate trust. Use **Backend health** to check HTTPS reachability. If Expo Go on Android cannot trust the local CA, the planned fallback is a development build with a debug-only CA trust configuration. [Mobile setup](MOBILE_SETUP.md) · [Apple certificate trust](https://support.apple.com/en-ie/102390) · [Android debug-only trust settings](https://developer.android.com/privacy-and-security/security-config#DebugOverrides)

P2.07 successfully verified trusted Expo HTTPS on a physical iPhone 17 on December 4, 2026. Expo Go also rejected the connection with full trust disabled. P2.09 reproduced trusted HTTPS from a fresh clone with its own local CA. [P2.07 device evidence](EXPO_HTTPS_VERIFICATION.md#expo-go-evidence)

Full trust allows the iPhone to accept TLS certificates issued by that CA for other hostnames, including outside LineUp. Enable it only for the public root exported from your own development stack. When testing ends or the CA is replaced, turn off full trust for that root under **Settings → General → About → Certificate Trust Settings**. Then go to **Settings → General → VPN & Device Management**, select the LineUp development certificate profile you installed, and tap **Remove Profile** or **Delete Profile**. [Apple certificate trust](https://support.apple.com/en-ie/102390) · [Apple profile removal](https://support.apple.com/en-gb/guide/personal-safety/ips327569a75/web)

### Recover iPhone certificate trust

If iOS still rejects HTTPS with a matching CA fingerprint and full trust enabled, remove the affected LineUp profile under **Settings → General → VPN & Device Management**. [Reinstall the verified public certificate and enable full trust](#prepare-the-iphone-for-expo-go), then reopen Expo Go and retry. Keep TLS verification enabled and the private key in Caddy's volume.

## Address changes and persistent storage

If the Windows LAN address changes, update the TLS identity or DNS record, the bind IP if set, and the mobile origin as appropriate. Recreate Caddy with `docker compose up -d caddy`. Caddy issues and renews leaf certificates under the persisted CA. The client must use the exact certificate identity even when the proxy is reachable by another address. For startup issues, check `docker compose logs caddy`, verify the address still belongs to the Windows host, and check whether 8443 is already in use.

`docker compose down` retains both the Caddy and PostgreSQL named volumes. PostgreSQL reads its initial role, password, and database settings when `postgres_data` is empty. The PostgreSQL 18 image stores its cluster under `/var/lib/postgresql/18/docker` inside that volume. Removing Caddy's `caddy_data` volume removes the stored CA identity, so the next start creates a root that must be exported and trusted again. Remove stale trust from test devices when retiring a root. Avoid `docker compose down --volumes` for ordinary shutdown because it also deletes PostgreSQL data. [Caddy certificate storage](https://caddyserver.com/docs/automatic-https#local-https)

## P2.09 fresh-clone verification

The project operator reproduced the setup from a fresh clone on December 4, 2026 at 05:31 CET. Device and software versions are carried forward from the verified P2.07 environment. The operator supplied a screenshot of the successful result, which was reviewed in the conversation.

| Item | Recorded result |
|---|---|
| Fresh-clone baseline | Merged `main` at `03c63b9` |
| Device and software | iPhone 17, iOS 27.2, Expo Go 58.0.5, Expo SDK 58 |
| HTTPS origin | `https://192.168.0.205:8444` |
| Metro session opened on the iPhone | `exp://192.168.0.205:8082` |
| Exported public certificate | `lineup-p209-root.cer` |
| DER SHA-256 | `F6B86BD7762CA53E431241389704FA645C4F9000F15ADF86A21FD53CBD50C7C8` |
| Certificate transfer | The operator confirmed an exact fingerprint match before installation. |
| TLS certificate validation | Remained enabled throughout the test. |
| Expo Go result | **Backend is responding.** |

The isolated Compose project used its own database and CA volumes. A temporary Compose override published Caddy on the Windows LAN IPv4 at TCP 8444 because the original stack already used 8443. The clone's `EXPO_PUBLIC_API_BASE_URL` selected that origin, and Metro ran with `--lan --port 8082` and the Windows LAN IPv4 as the advertised host. These settings applied only to the verification clone. The standard setup uses the HTTPS port and Metro command documented in the [developer runbook](../README.md).

Before the device check, PostgreSQL and FastAPI reached healthy status, the host verified the issuer and LAN IP identity and received HTTP 200 with exactly `{"status":"ok"}`, and Metro served the iOS development bundle containing the verification origin. Android physical-device execution, live redirect behavior and device-side hostname mismatch remain unverified. Authentication-specific HTTPS verification remains for P3.04.
