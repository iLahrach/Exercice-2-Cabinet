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
        self.post_value(value, signed=signed)

    def post_value(self, value, signed=True, account="8188"):
        body = json.dumps(
            {"entry": [{"id": account, "changes": [{"value": value}]}]}
        ).encode()
        signature = "sha256=" + hmac.digest(b"secret", body, "sha256").hex()
        result = self.client.post(
            "/webhook",
            content=body,
            headers={"X-Hub-Signature-256": signature if signed else "invalid"},
        )
        self.assertEqual(result.status_code, 200 if signed else 403)

    def test_unknown_scoped_sender_is_not_a_phone(self):
        (self.home / "config.json").write_text(json.dumps(config(sim=True)))
        msg = {
            "type": "document",
            "id": "evt",
            "from_user_id": "MA.1234",
            "document": {"id": "media", "mime_type": "application/pdf"},
        }
        value = {
            "metadata": {"phone_number_id": "1000"},
            "contacts": [{"user_id": "MA.1234", "wa_id": "33000000001"}],
            "messages": [msg],
        }
        self.post_value(value)
        self.post_value(value)
        self.gateway.download.assert_not_called()
        self.gateway.send.assert_not_called()
        self.assertEqual(self.db.execute("SELECT count(*) FROM inbox").fetchone(), (0,))

    def test_wrong_account_or_line(self):
        os.environ["WHATSAPP_BUSINESS_ACCOUNT_ID"] = "8188"
        (self.home / "config.json").write_text(json.dumps(config(sim=True)))
        msg = {
            "type": "document",
            "id": "evt",
            "from": "33000000001",
            "document": {"id": "media", "mime_type": "application/pdf"},
        }
        value = {"metadata": {"phone_number_id": "1000"}, "messages": [msg]}
        self.post_value(value, account="2221")
        self.post_value(dict(value, metadata={"phone_number_id": "999"}))
        self.assertFalse(self.gateway.mock_calls)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM events").fetchone(), (0,)
        )

    def test_malformed_batch_and_replay(self):
        (self.home / "config.json").write_text(json.dumps(config(sim=True)))
        self.gateway.download.return_value = (
            HOME / "fixtures/bilan-P01.pdf"
        ).read_bytes()
        good = {
            "type": "document",
            "id": "evt",
            "from": "33000000001",
            "document": {"id": "media", "mime_type": "application/pdf"},
        }
        batch = [
            None,
            {},
            dict(good, document=None),
            dict(good, id=None),
            dict(good, **{"from": []}),
            good,
            good,
        ]
        self.post_value(
            {
                "metadata": {"phone_number_id": "1000"},
                "messages": batch,
                "statuses": [{}, None],
            }
        )
        self.gateway.download.assert_called_once_with("media")
        self.gateway.send.assert_called_once_with(
            "1000",
            "33000000001",
            None,
            (HOME / "fixtures/ordonnance-P01.pdf").read_bytes(),
        )

    def test_relink_after_new_authorization(self):
        from . import medical, pairing

        os.environ["WHATSAPP_BUSINESS_ACCOUNT_ID"] = "8188"
        value = {"contacts": [{"user_id": "A"}]}
        message = {"id": "id", "from_user_id": "A", "type": "document"}
        with self.db:
            medical.migrate(self.db, config(sim=True))
            rid = self.db.execute("SELECT id FROM rx WHERE pid='P01'").fetchone()[0]
            for _ in range(2):
                medical.activate(self.db, "P01", rid)
                self.assertIsNone(pairing.resolve(self.db, "1000", value, message))
                phone, code = pairing.issue(self.db, "1000", "P01")
                pairing.resolve(
                    self.db,
                    "1000",
                    value,
                    dict(message, type="text", text={"body": code}),
                )
                self.assertEqual(
                    pairing.resolve(self.db, "1000", value, message)[0], phone
                )

    def test_scoped_challenge(self):
        from . import medical, pairing

        os.environ["WHATSAPP_BUSINESS_ACCOUNT_ID"] = "8188"
        with self.db:
            medical.migrate(self.db, config(sim=True))
            phone, token = pairing.issue(self.db, "1000", "P01")

        def send(uid, code=None, line="1000", account="8188", contact=None, mid="evt"):
            msg = {
                "type": "text",
                "from_user_id": uid,
                "id": mid,
                "text": {"body": code},
            }
            if code is None:
                msg = {
                    "type": "document",
                    "id": mid,
                    "from_user_id": uid,
                    "document": {"id": "media", "mime_type": "application/pdf"},
                }
            self.post_value(
                {
                    "metadata": {"phone_number_id": line},
                    "contacts": [{"user_id": contact or uid}],
                    "messages": [msg],
                },
                account=account,
            )

        send("A", token, line="999")
        send("A", token, account="2221")
        send("A", token, contact="B")
        send("A", "x" * 24)
        with patch("cabinet_app.pairing.time.time", return_value=9999999999):
            send("A", token)
        send("A")
        self.gateway.download.assert_not_called()
        send("A", token)

        def change_link(_):
            with closing(sqlite3.connect(self.home / "dispatch.db")) as conn, conn:
                conn.execute("UPDATE scoped_links SET identity=NULL")
            return (HOME / "fixtures/bilan-P01.pdf").read_bytes()

        self.gateway.download.side_effect = change_link
        send("A", mid="changed")
        self.gateway.send.assert_not_called()
        self.gateway.download.reset_mock(side_effect=True)
        with self.db:
            phone, token = pairing.issue(self.db, "1000", "P01")
        send("A", token)
        send("B", token)
        send("B")
        self.gateway.download.assert_not_called()
        self.gateway.download.return_value = (
            HOME / "fixtures/bilan-P02.pdf"
        ).read_bytes()
        send("A", mid="cross")
        self.gateway.send.assert_not_called()
        self.gateway.download.return_value = (
            HOME / "fixtures/bilan-P01.pdf"
        ).read_bytes()
        send("A")
        send("A")
        send("A", mid="repeat")
        self.gateway.send.assert_called_once_with(
            "1000", phone, None, (HOME / "fixtures/ordonnance-P01.pdf").read_bytes()
        )
        with self.db:
            medical.revoke(self.db, "P01")
        self.gateway.download.reset_mock()
        send("A", mid="revoked")
        self.gateway.download.assert_not_called()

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
