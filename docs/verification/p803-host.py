"""Verify the disposable P8.03 stack over trusted HTTPS using the host-only loss fixture."""

import json
import ssl
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


origin, raw_folder = sys.argv[1:]
folder = Path(raw_folder)
if not folder.name.startswith("lineup-p803-device-"):
    raise SystemExit("Use only a P8.03 device folder")
password = (folder / "player-password.txt").read_text().strip()
client = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=str(folder / "root.crt"))))
prefix = "/api/v1"
device = "/me/enrollments/76b6ab7b-ae7e-41c5-91ae-87cde0a7d603"
host = "/me/enrollments/76b6ab7b-ae7e-41c5-91ae-87cde0a7d604"


def call(path, *, token=None, body=None, status=200):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(origin + prefix + path, headers=headers,
                      data=json.dumps(body).encode() if body is not None else None)
    try:
        with client.open(request, timeout=10) as response:
            actual, result = response.status, response.read()
    except HTTPError as error:
        actual, result = error.code, error.read()
    if actual != status:
        raise RuntimeError(f"{path} expected HTTP {status}, got {actual}")
    return result.decode() if status == 503 else json.loads(result)


def login(name):
    return call("/auth/login", body={"email": f"p803-{name}@example.test", "password": password})["data"]["access_token"]


def own_games(token):
    return {row["activity"]["sport"]: row for row in call("/me/enrollments", token=token)["data"]}


a, b, manager = (login(name) for name in ("a", "b", "manager"))
assert call(device, token=b, status=404)["error"]["code"] == "ENROLLMENT_NOT_FOUND"
assert call(device + "/cancellation", token=b, body={}, status=404)["error"]["code"] == "ENROLLMENT_NOT_FOUND"
assert call(device + "/cancellation", token=manager, body={}, status=403)["error"]["code"] == "ROLE_FORBIDDEN"
assert call(device, token=a)["data"]["cancellation_allowed"]
games = own_games(a)
assert games["tennis"]["activity"]["enrollment_availability"] == "closed"
assert games["tennis"]["activity"]["confirmation_status"] == "confirmed"
assert not games["tennis"]["cancellation_allowed"]
assert games["volleyball"]["participation_status"] == "cancelled_by_activity"
assert games["padel"]["payment"]["adjustment"] == {"kind": "reversal", "status": "needs_attention"}
failure = own_games(b)["padel"]
assert (failure["participation_status"], failure["payment"]["status"]) == ("removed_for_payment_failure", "failed")

assert call(host + "/cancellation", token=b, body={}, status=503).startswith("Verification proxy withheld")
committed = call(host, token=b)["data"]
assert committed["participation_status"] == "cancelled_by_player"
assert committed["activity"]["confirmation_status"] == "confirmed"
assert committed["activity"]["participant_count"] == 0
assert call(host + "/cancellation", token=b, body={})["data"]["ended_at"] == committed["ended_at"]
deadline = monotonic() + 40
while monotonic() < deadline:
    record = call(host, token=b)["data"]
    if record["payment"]["status"] == "refunded":
        assert record["payment"]["adjustment"] == {"kind": "refund", "status": "succeeded"}
        print("Trusted HTTPS checks passed for expiry, role and ownership, failed payment, reversal Needs Attention, and lost response recovery")
        break
    sleep(0.25)
else:
    raise RuntimeError("The host fixture refund did not complete")
