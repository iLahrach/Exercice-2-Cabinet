"""Isolated integration tests. Run only using scripts/check_postgres.py."""

import base64
import hmac
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from cloud import api, dashboard, pipeline, transport
from cloud.db import DOMAINS, connect, migrate


def restricted(prefix):
    @contextmanager
    def role(domain):
        with connect(domain) as db:
            db.conn.execute(
                psycopg.sql.SQL("SET ROLE {}").format(
                    psycopg.sql.Identifier(prefix + "_" + domain)
                )
            )
            yield db

    return role


class Cloud(unittest.TestCase):
    def setUp(self):
        for domain in DOMAINS:
            assert os.environ[domain.upper() + "_DSN"].startswith(
                "postgresql://tester:"
            ) and not os.getenv("SQL_CONNECTION")
            migrate(domain)
            migrate(domain)
            with connect(domain) as db:
                db.conn.execute(Path("cloud/grants.sql").read_text())
        self.enterContext(patch.object(dashboard, "connect", restricted("admin")))
        self.enterContext(patch.object(pipeline, "connect", restricted("inbox")))
        self.enterContext(
            patch.dict(
                os.environ,
                WHATSAPP_PHONE_NUMBER_ID="10002",
                META_APP_SECRET="fixture",
                K_SERVICE="cabinet-portal",
            )
        )
        self.gateway = Mock()
        self.gateway.send.return_value = "ack-" + uuid4().hex
        self.tasks = []
        self.enterContext(
            patch.object(transport, "prescription", side_effect=lambda pdf: pdf)
        )
        self.enterContext(patch.object(transport, "store"))
        self.client = TestClient(dashboard.app)
        self.client.headers["origin"] = "http://127.0.0.1:8081"

    def send(self, line, msg):
        payload = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": line},
                                "messages": [msg],
                            }
                        }
                    ]
                }
            ]
        }
        raw = json.dumps(payload).encode()
        headers = {
            "X-Hub-Signature-256": "sha256="
            + hmac.digest(b"fixture", raw, "sha256").hex()
        }
        client = TestClient(api.webhook)
        self.assertEqual(client.post("/webhook", content=raw).status_code, 403)
        self.assertEqual(
            client.post("/webhook", content=raw, headers=headers).status_code, 200
        )

    def run_task(self, domain):
        self.tasks.clear()
        with patch.object(pipeline, "connect", restricted("publish")):
            pipeline.publish(domain, lambda d, t, a: self.tasks.append(t))
        self.assertEqual(len(self.tasks), 1)
        with (
            patch.object(pipeline, "connect", restricted("work")),
            ThreadPoolExecutor(2) as pool,
        ):
            list(
                pool.map(
                    lambda _: pipeline.work(domain, self.tasks[0], self.gateway),
                    range(2),
                )
            )

    def post(self, **body):
        r = self.client.post("/api/live", json=body)
        self.assertEqual(r.status_code, 200, r.text[:100])
        return r.json()

    def test_unverified_document_not_queued(self):
        with patch.object(pipeline, "queue") as queue:
            self.send(
                "10002",
                {
                    "type": "document",
                    "id": "one",
                    "from_user_id": "MA.123",
                    "document": {"id": "d"},
                },
            )
            self.send("10002", {"type": "document", "id": "two", "from": "33000000001"})
            queue.assert_not_called()

    def test_medical(self):
        pdf = Path("cabinet_app/fixtures/ordonnance-P01.pdf").read_bytes()
        state = self.post(
            action="add",
            id="P01",
            phone="33000000001",
            prescription=base64.b64encode(pdf).decode(),
        )
        p = state["patients"][0]
        msg = {
            "from": p["phone"],
            "id": "bad",
            "type": "document",
            "document": {"id": "d", "mime_type": "application/pdf"},
        }
        for who in ("P02", "P01"):
            self.gateway.download.return_value = Path(
                "cabinet_app/fixtures/bilan-" + who + ".pdf"
            ).read_bytes()
            self.send("10002", dict(msg, id=who))
            self.run_task("dispatch")
        self.gateway.send.assert_not_called()
        state = self.post(action="allow", **p)
        self.assertEqual(
            [r["decision"] for r in state["reports"]],
            ["Non autorisé", "Bilan non conforme"],
        )
        p = state["patients"][0]
        decision = dict(
            p,
            action="approve",
            record=state["reports"][0]["id"],
            reason="Test cloud",
            confirm=True,
            request=uuid4().hex,
            line="10002",
        )
        self.assertEqual(self.post(**decision)["deliveries"][0]["state"], "queued")
        self.assertEqual(self.client.post("/api/live", json=decision).status_code, 400)
        self.run_task("dispatch")
        self.gateway.send.assert_called_once_with("10002", p["phone"], None, pdf)
        self.send("10002", dict(msg, id="again"))
        self.run_task("dispatch")
        self.assertEqual(self.post()["reports"][0]["decision"], "Doublon bloqué")
        self.assertEqual(self.gateway.send.call_count, 1)
        status = {
            "id": self.gateway.send.return_value,
            "recipient_id": p["phone"],
            "status": "delivered",
        }
        pipeline.ingest(
            {
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "metadata": {"phone_number_id": "10002"},
                                    "statuses": [status],
                                }
                            }
                        ]
                    }
                ]
            }
        )
        self.run_task("dispatch")
        self.assertEqual(self.post()["deliveries"][0]["state"], "delivered")
        resend = dict(
            decision,
            action="resend",
            last=self.post()["deliveries"][0]["id"],
            request=uuid4().hex,
        )
        self.post(**resend)
        self.post(action="revoke", **p)
        self.run_task("dispatch")
        self.assertEqual(self.post()["deliveries"][0]["state"], "failed")
        self.assertEqual(self.gateway.send.call_count, 1)

    def test_role_isolation(self):
        for role in ("inbox", "publish"):
            with restricted(role)("dispatch") as db:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    db.execute("SELECT pdf FROM rx")
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    db.execute("SELECT body FROM outbox")

    def test_boundaries(self):
        self.assertEqual(
            self.client.post(
                "/api/live", json={}, headers={"Origin": "https://example.org"}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post("/api/simulation", json={}).status_code, 404)
        self.assertEqual(
            self.client.post("/api/live", json={"action": "reset"}).status_code, 400
        )
        self.assertEqual(TestClient(api.worker).get("/").status_code, 404)
        with patch.dict(os.environ, K_SERVICE="other"):
            self.assertEqual(self.client.get("/").status_code, 403)


class Transport(unittest.TestCase):
    def test_task_contains_only_reference_and_correct_audience(self):
        token = uuid4()
        settings = {
            "QUEUE_ROOT": "projects/example/locations/europe-west1",
            "DISPATCH_URL": "https://dispatch.example",
            "DISPATCH_CALLER": "caller@example.org",
        }
        with (
            patch.dict(os.environ, **settings),
            patch.object(transport, "session") as session,
        ):
            session.return_value.post.return_value.status_code = 409
            transport.enqueue("dispatch", token, 0)
            call = session.return_value.post.call_args
            task = call.kwargs["json"]["task"]
            req = task["httpRequest"]
            self.assertTrue(
                task["name"].endswith("cabinet-dispatch/tasks/t-" + str(token) + "-0")
            )
            self.assertEqual(
                json.loads(base64.b64decode(req["body"])), {"token": str(token)}
            )
            self.assertEqual(req["oidcToken"]["audience"], settings["DISPATCH_URL"])
            self.assertEqual(req["url"], settings["DISPATCH_URL"] + "/work")

    def test_storage_integrity(self):
        with (
            patch.dict(os.environ, RX_BUCKET="test"),
            patch.object(transport, "session") as session,
        ):
            pdf = b"fictional"
            transport.store(pdf)
            self.assertEqual(
                session.return_value.post.call_args.kwargs["params"][
                    "ifGenerationMatch"
                ],
                0,
            )
            session.return_value.get.return_value.content = b"different"
            with self.assertRaises(ValueError):
                transport.prescription(pdf)
            session.return_value.get.return_value.content = pdf
            self.assertEqual(transport.prescription(pdf), pdf)

    def test_scheduler_failures(self):
        with patch.object(pipeline, "publish", side_effect=TimeoutError) as publish:
            self.assertEqual(
                TestClient(api.publisher).post("/publish").status_code, 503
            )
            self.assertEqual(publish.call_count, 1)
