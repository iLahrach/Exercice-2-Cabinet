"""Offline checks for the independent cabinet_app package."""

import hmac
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from . import dashboard
from .settings import HOME, config
from .webhook import build


class Webhook(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                clear=True,
                META_APP_SECRET="secret",
                VERIFY_TOKEN="challenge",
                WHATSAPP_PHONE_NUMBER_ID="1000",
            )
        )
        self.gateway = Mock()
        self.gateway.send.return_value = "provider-id"
        self.client = self.enterContext(
            TestClient(build(self.home, lambda: self.gateway))
        )
        self.db = self.enterContext(closing(sqlite3.connect(self.home / "dispatch.db")))

    def send(self, kind, mid="event", line="1000", signed=True, **fields):
        msg = {"id": mid, "from": "33000000001", "type": kind, **fields}
        value = {"metadata": {"phone_number_id": line}, "messages": [msg]}
        body = json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()
        signature = "sha256=" + hmac.digest(b"secret", body, "sha256").hex()
        result = self.client.post(
            "/webhook",
            content=body,
            headers={"X-Hub-Signature-256": signature if signed else "invalid"},
        )
        self.assertEqual(result.status_code, 200 if signed else 403)

    def test_boundary(self):
        result = self.client.get(
            "/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "challenge",
                "hub.challenge": "7",
            },
        )
        self.assertEqual(result.text, "7")
        self.assertEqual(self.client.get("/").status_code, 404)
        self.assertEqual(self.client.post("/api/live").status_code, 404)
        self.send("text", signed=False)
        self.send("document", line="999")
        self.send("audio")
        self.assertFalse(self.gateway.mock_calls)
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertIn("persons", tables)
        self.assertFalse(
            tables.intersection({"stock", "sales", "history", "drafts", "quotes"})
        )

    def test_documents(self):
        cfg = config(sim=True)
        (self.home / "config.json").write_text(json.dumps(cfg))
        for mid, pid in enumerate(("P02", "P01", "P01")):
            self.gateway.download.return_value = (
                HOME / "fixtures" / f"bilan-{pid}.pdf"
            ).read_bytes()
            self.send(
                "document",
                mid=str(mid),
                document={"mime_type": "application/pdf", "id": "doc"},
            )
        self.gateway.send.assert_called_once_with(
            "1000",
            "33000000001",
            None,
            (HOME / "fixtures/ordonnance-P01.pdf").read_bytes(),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT decision FROM inbox ORDER BY id DESC LIMIT 1"
            ).fetchone(),
            ("Doublon bloqué",),
        )

    def test_private_dashboard(self):
        runtime = SimpleNamespace(
            HOME=self.home,
            ROOT=self.home / "private",
            CODE=self.home / "private" / "code",
            LIVE=self.home / "dispatch.db",
            SIM=self.home / "simulation.db",
            initial=lambda sim: config(HOME if sim else self.home, sim),
            ALLOWED_HOSTS=("127.0.0.1:8791",),
        )
        origin = "http://127.0.0.1:8791"
        with TestClient(
            dashboard.build(runtime), base_url=origin, headers={"origin": origin}
        ) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.post("/api/live", json={}).status_code, 401)
            result = client.post(
                "/api/simulation",
                json={"action": "simulate", "sender": "P01", "source": "P01"},
            )
            self.assertEqual(result.json()["count"], 1)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM deliveries").fetchone(), (0,)
            )
