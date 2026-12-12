param(
    [Parameter(Mandatory = $true)]
    [string] $LanIp,
    [ValidateRange(1024, 65535)]
    [int] $Port = 8447
)

$ErrorActionPreference = 'Stop'
$parsed = [System.Net.IPAddress]::Parse($LanIp)
if ($parsed.ToString() -ne $LanIp -or $LanIp -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)') {
    throw 'Use the private IPv4 address of the Windows adapter shared by the iPhone.'
}
if (!(Test-Path -LiteralPath 'compose.yaml') -or !(Test-Path -LiteralPath 'docs/verification/p803-seed.py')) {
    throw 'Run this script from the repository root.'
}

$project = "lineup-p803-device-$([Guid]::NewGuid().ToString('N').Substring(0, 8))"
$folder = ".toolchain/$project"
New-Item -ItemType Directory -Force -Path .toolchain | Out-Null
New-Item -ItemType Directory -Path $folder | Out-Null
$password = [Guid]::NewGuid().ToString('N')
$key = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
$dbPassword = [Guid]::NewGuid().ToString('N')
@"
APP_ENV=development
POSTGRES_DB=lineup_p803_device
POSTGRES_USER=lineup
POSTGRES_PASSWORD=$dbPassword
DATABASE_URL=postgresql+psycopg://lineup:${dbPassword}@db:5432/lineup_p803_device
LOCAL_TLS_HOST=$LanIp
LOCAL_TLS_BIND_IP=$LanIp
JWT_SIGNING_SECRET=$key
JWT_ISSUER=$project
JWT_AUDIENCE=lineup-p803-device-mobile
"@ | Set-Content -Encoding ascii -LiteralPath "$folder/device.env"
Set-Content -Encoding ascii -LiteralPath "$folder/player-password.txt" -Value $password
@"
services:
  api:
    image: ${project}-api
  loss:
    image: ${project}-api
    pull_policy: never
    command: ["python", "/device-loss.py"]
    networks: [backend]
    volumes:
      - ./docs/verification/p803-loss.py:/device-loss.py:ro
  caddy:
    ports: !override
      - target: 443
        published: "$Port"
        host_ip: $LanIp
        protocol: tcp
    volumes:
      - type: bind
        source: ./$folder/Caddyfile
        target: /etc/caddy/Caddyfile
        read_only: true
"@ | Set-Content -Encoding ascii -LiteralPath "$folder/compose.yaml"
@'
{
    admin off
    auto_https disable_redirects
    default_sni {$LOCAL_TLS_HOST}
    skip_install_trust
}
https://{$LOCAL_TLS_HOST} {
    tls internal
    @loss {
        method POST
        path /api/v1/me/enrollments/76b6ab7b-ae7e-41c5-91ae-87cde0a7d603/cancellation /api/v1/me/enrollments/76b6ab7b-ae7e-41c5-91ae-87cde0a7d604/cancellation
    }
    handle @loss {
        reverse_proxy loss:9000
    }
    handle {
        reverse_proxy api:8000
    }
}
'@ | Set-Content -Encoding ascii -LiteralPath "$folder/Caddyfile"

$composeArgs = @('compose','-p',$project,'--env-file',"$folder/device.env",'-f','compose.yaml','-f',"$folder/compose.yaml")
$settings = @('APP_ENV','POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','DATABASE_URL','TEST_DATABASE_URL',
    'LOCAL_TLS_HOST','LOCAL_TLS_BIND_IP','JWT_SIGNING_SECRET','JWT_ISSUER','JWT_AUDIENCE','COMPOSE_PROJECT_NAME')
$prior = @{}
try {
    foreach ($name in $settings) {
        $prior[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    docker @composeArgs config --quiet
    if ($LASTEXITCODE) { throw 'Device Compose configuration failed' }
    docker @composeArgs build api
    if ($LASTEXITCODE) { throw 'Device API build failed' }
    docker @composeArgs up -d --wait --wait-timeout 90 db
    if ($LASTEXITCODE) { throw 'Device database did not become healthy' }
    docker @composeArgs run --rm --no-deps -T api alembic upgrade head
    if ($LASTEXITCODE) { throw 'Device migration failed' }
    Get-Content -Raw -LiteralPath docs/verification/p803-seed.py |
        docker @composeArgs run --rm --no-deps -T -e "LINEUP_P803_PASSWORD=$password" api python -
    if ($LASTEXITCODE) { throw 'Device fixture failed' }
    docker @composeArgs up -d --no-build --wait --wait-timeout 90
    if ($LASTEXITCODE) { throw 'Device services did not become healthy' }
    docker @composeArgs cp caddy:/data/caddy/pki/authorities/local/root.crt "$folder/root.crt"
    if ($LASTEXITCODE) { throw 'Public CA export failed' }
    @'
from pathlib import Path
import ssl
import sys
from urllib.request import build_opener, HTTPSHandler, ProxyHandler

root = Path(sys.argv[1])
root.with_suffix(".cer").write_bytes(ssl.PEM_cert_to_DER_cert(root.read_text()))
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
tls.load_verify_locations(cafile=str(root))
client = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
with client.open(sys.argv[2], timeout=10) as response:
    if response.status != 200 or response.read() != b'{"status":"ok"}':
        raise SystemExit("Unexpected health response")
print("Verified trusted HTTPS and health 200")
'@ | py -3.12 - "$folder/root.crt" "https://${LanIp}:${Port}/health"
    if ($LASTEXITCODE) { throw 'Host HTTPS verification failed' }
    Get-FileHash -LiteralPath "$folder/root.cer" -Algorithm SHA256
} finally {
    foreach ($name in $prior.Keys) { [Environment]::SetEnvironmentVariable($name, $prior[$name], 'Process') }
    Write-Output "Device project: $project"
    Write-Output "Device files: $folder"
    Write-Output "HTTPS origin: https://${LanIp}:${Port}"
}
