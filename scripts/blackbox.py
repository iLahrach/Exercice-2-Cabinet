"""HTTP-only checks executed inside the isolated production container."""

import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request


def request(url: str, data: bytes | None = None, headers: dict | None = None):
    """Return HTTP status and response without logging payloads."""
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, data=data, headers=headers or {}), timeout=5
        ) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


if sys.argv[1] == "webhook":
    base = "http://127.0.0.1:8080/webhook"
    assert request(base)[0] == 403
    assert request(
        base + "?hub.mode=subscribe&hub.verify_token=challenge&hub.challenge=42"
    ) == (200, b"42")
    payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "999"},
                                "messages": [],
                            }
                        }
                    ]
                }
            ]
        }
    ).encode()
    assert request(base, payload)[0] == 403
    signature = "sha256=" + hmac.new(b"fixture", payload, hashlib.sha256).hexdigest()
    assert request(base, payload, {"x-hub-signature-256": signature})[0] == 200
else:
    base = "http://127.0.0.1:18791"
    assert request(base + "/")[0] == 200
    assert (
        request(
            base + "/api/live",
            b"{}",
            {"Content-Type": "application/json", "Origin": base},
        )[0]
        == 401
    )
