"""Run inside a disposable container with --network none."""

import hmac
import importlib.util
import json
import os
import sys
import warnings
from pathlib import Path
from unittest.mock import patch

assert os.getuid() != 0
assert not list(Path("/app").rglob(".env"))
assert not list(Path("/app").rglob("*.db"))
assert importlib.util.find_spec("piolet") is None
assert importlib.util.find_spec("langgraph") is None
os.environ.update(
    META_APP_SECRET="fixture",
    VERIFY_TOKEN="challenge",
    WHATSAPP_PHONE_NUMBER_ID="10001",
)
from starlette.exceptions import StarletteDeprecationWarning

with warnings.catch_warnings():
    warnings.simplefilter("error", StarletteDeprecationWarning)
    from fastapi.testclient import TestClient

cloud = sys.argv[1] == "cloud"
if cloud:
    from cloud.api import publisher, worker
    from cloud.api import webhook as app

    assert TestClient(worker).get("/webhook").status_code == 404
    assert TestClient(publisher).get("/webhook").status_code == 404
else:
    from cabinet_app.webhook import app

with TestClient(app) as client:
    assert client.get("/api/live").status_code == 404
    assert client.get("/webhook").status_code == 403
    assert (
        client.get(
            "/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.challenge": "42",
                "hub.verify_token": "challenge",
            },
        ).text
        == "42"
    )
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "999"},
                            "messages": [
                                {"type": "document", "from": "1", "id": "example"}
                            ],
                        }
                    }
                ]
            }
        ]
    }
    raw = json.dumps(payload).encode()
    assert client.post("/webhook", content=raw).status_code == 403
    signature = "sha256=" + hmac.digest(b"fixture", raw, "sha256").hex()
    with patch(
        "cloud.pipeline.connect" if cloud else "cabinet_app.webhook.Gateway.send",
        side_effect=AssertionError,
    ) as action:
        assert (
            client.post(
                "/webhook", content=raw, headers={"x-hub-signature-256": signature}
            ).status_code
            == 200
        )
        action.assert_not_called()

if cloud:
    from cloud.dashboard import app as private

    assert TestClient(private).get("/").status_code == 403
    os.environ["K_SERVICE"] = "cabinet-portal"
    assert TestClient(private).get("/").status_code == 200
    assert TestClient(private).post("/api/live", json={}).status_code == 403
else:
    from cabinet_app.dashboard import app as private

    origin = "http://127.0.0.1:" + os.getenv("CABINET_UI_PORT", "8791")
    with TestClient(private, base_url=origin, headers={"origin": origin}) as portal:
        assert portal.get("/").status_code == 200
        assert portal.post("/api/live", json={}).status_code == 401
        assert (
            portal.post(
                "/api/simulation",
                json={"action": "simulate", "source": "P01", "sender": "P01"},
            ).json()["count"]
            == 1
        )

print("Smoke OK", sys.argv[1])
