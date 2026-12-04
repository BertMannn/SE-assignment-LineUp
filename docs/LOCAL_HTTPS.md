# P2.06 local HTTPS

The official `caddy:2.11.9-alpine` image pins the Caddy patch version and runs as a Linux container on Docker Desktop. Caddy issues a certificate for `LOCAL_TLS_HOST` from its internal CA and forwards request paths to `api:8000`. Only Caddy joins both the ingress bridge and the internal backend bridge. Only TCP 8443 on the selected Windows LAN address is published. Caddy accepts HTTPS on container port 443, with HTTP redirects and the admin listener disabled. [Official Caddy image](https://hub.docker.com/_/caddy) · [Caddy local HTTPS](https://caddyserver.com/docs/automatic-https#local-https) · [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/)

## Select the LAN endpoint and start Compose

1. Run `ipconfig` on Windows. Use the private IPv4 from the active Wi-Fi or Ethernet adapter that shares the iPhone's LAN. Virtual adapters, loopback addresses, and wildcard addresses are unsuitable for the phone.
2. In the ignored root `.env`, set `LOCAL_TLS_HOST` to that IPv4 address, with no scheme, port, or path. If you have a hostname that resolves to the same address on both devices, use it as `LOCAL_TLS_HOST` and set `LOCAL_TLS_BIND_IP` to the Windows LAN IPv4. An empty bind override uses `LOCAL_TLS_HOST`, and Compose rejects an empty TLS host. Use a specific LAN address for the bind. Set `POSTGRES_PASSWORD` as described in the [Compose setup](LOCAL_COMPOSE.md).
3. If Windows blocks access from the phone, check Windows Defender Firewall and the Wi-Fi network profile. Use a trusted private network and, if a rule is needed, scope inbound TCP 8443 to the selected local address, Private profile, and the phone or local subnet. Check for Wi-Fi client isolation if both devices are connected but cannot reach one another. Keep the port local to the LAN and avoid router port forwarding. [Docker Desktop firewall behavior](https://docs.docker.com/desktop/features/networking/#firewalls-and-endpoint-protection)

From the repository root in PowerShell:

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose exec -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose ps
```

## Export the public CA and verify from Windows

Copy the one public root certificate into the Git-ignored certificate directory. The private key remains in Caddy's `/data` volume.

```powershell
New-Item -ItemType Directory -Force infra/certs | Out-Null
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt infra/certs/lineup-local-ca.crt
```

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

## Prepare the iPhone for P2.07

1. Convert the exported public certificate for transfer if needed. Run `& $lineupOpenSsl x509 -in $lineupCa -outform DER -out infra/certs/lineup-local-ca.cer`. Transfer only that public `.cer` using a private method you control.
2. On the iPhone used in P2.05 (iOS 27.2 and Expo Go 58.0.5), open the certificate. Open **Profile Downloaded** in Settings or select the downloaded profile under **Settings → General → VPN & Device Management**. Tap **Install** and follow the prompts. Then go to **Settings → General → About → Certificate Trust Settings** and enable full trust for the imported root.
3. For P2.07, set `EXPO_PUBLIC_API_BASE_URL` in ignored `mobile/.env` to `https://<LOCAL_TLS_HOST>:8443`, using the exact address or hostname in the certificate. Reload LineUp as described in the [mobile setup guide](MOBILE_SETUP.md). Trusted Expo HTTPS still needs a device run. The planned Android fallback, if Expo Go cannot trust the local CA, is an Android development build with a debug-only CA trust configuration. [Apple certificate trust](https://support.apple.com/en-ie/102390) · [Android debug-only trust settings](https://developer.android.com/privacy-and-security/security-config#DebugOverrides)

Full trust allows the iPhone to accept TLS certificates issued by that CA for other hostnames, including outside LineUp. Enable it only for the public root exported from your own development stack. When testing ends or the CA is replaced, turn off full trust for that root under **Settings → General → About → Certificate Trust Settings**. Then go to **Settings → General → VPN & Device Management**, select the LineUp development certificate profile you installed, and tap **Remove Profile** or **Delete Profile**. [Apple certificate trust](https://support.apple.com/en-ie/102390) · [Apple profile removal](https://support.apple.com/en-gb/guide/personal-safety/ips327569a75/web)

## Address changes and persistent storage

If the Windows LAN address changes, update the TLS identity or DNS record, the bind IP if set, and the mobile origin as appropriate. Recreate Caddy with `docker compose up -d caddy`. Caddy issues and renews leaf certificates under the persisted CA. The client must use the exact certificate identity even when the proxy is reachable by another address. For startup issues, check `docker compose logs caddy`, verify the address still belongs to the Windows host, and check whether 8443 is already in use.

`docker compose down` retains both the Caddy and PostgreSQL named volumes. Removing Caddy's `caddy_data` volume removes the stored CA identity, so the next start creates a root that must be exported and trusted again. Remove stale trust from test devices when retiring a root. Avoid `docker compose down --volumes` for ordinary shutdown because it also deletes PostgreSQL data. [Caddy certificate storage](https://caddyserver.com/docs/automatic-https#local-https)
