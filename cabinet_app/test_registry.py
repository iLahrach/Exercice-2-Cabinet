import base64
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from . import dashboard as clinic
from .service import handle, setup
from .settings import HOME, config


class Clinic(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        self.enterContext(
            patch.multiple(
                clinic,
                ROOT=root,
                HOME=root,
                initial=lambda sim: config(HOME, sim=True),
                SIM=root / "test.db",
                LIVE=root / "live.db",
                CODE=root / "code",
            )
        )
        self.enterContext(
            patch.dict(os.environ, ROUTING_CONFIG=json.dumps(config(HOME, sim=True)))
        )
        setup(clinic.LIVE)
        self.client = self.enterContext(
            TestClient(clinic.app, base_url="http://127.0.0.1:8791")
        )
        self.client.headers["origin"] = "http://127.0.0.1:8791"

    def post(self, data=None, live=False, expected=200):
        path = "/api/live" if live else "/api/simulation"
        headers = {"x-clinic-code": clinic.CODE.read_text()} if live else {}
        response = self.client.post(path, json=data or {}, headers=headers)
        self.assertEqual(response.status_code, expected, response.text[:100])
        return response.json()

    def run_case(self, sender, source):
        return self.post(dict(action="simulate", sender=sender, source=source))

    def test_access(self):
        self.assertEqual(self.client.post("/api/live", json={}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/simulation", json={}, headers={"origin": "https://other.test"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/", headers={"host": "other.test"}).status_code, 403
        )
        self.post({"action": "reset"}, True, 400)
        self.post({"action": "simulate"}, True, 400)
        self.post({"action": "line", "line": "123456"}, False, 400)

    def test_google_session_replaces_code_and_enforces_doctor_actions(self):
        credentials = {"doctor": "a" * 64, "assistant": "b" * 64}
        (clinic.ROOT / "google-access.json").write_text(json.dumps(credentials))
        old_code = {"x-clinic-code": clinic.CODE.read_text()}
        self.assertEqual(
            self.client.post("/api/live", json={}, headers=old_code).status_code, 401
        )
        self.assertEqual(
            self.client.get("/api/session").json(), {"method": "google", "role": None}
        )
        assistant = {"x-cabinet-google-access": credentials["assistant"]}
        doctor = {"x-cabinet-google-access": credentials["doctor"]}
        self.assertEqual(
            self.client.post("/api/live", json={}, headers=assistant).json()["role"],
            "assistant",
        )
        self.assertEqual(
            self.client.get("/api/session", headers=doctor).json()["role"], "doctor"
        )
        duplicate = [*assistant.items(), *doctor.items()]
        self.assertEqual(
            self.client.post("/api/live", json={}, headers=duplicate).status_code, 401
        )
        with patch("cabinet_app.cabinet.manage") as manage:
            manage.return_value = None
            for action in ("allow", "revoke", "approve", "resend", "line"):
                with self.subTest(action=action):
                    result = self.client.post(
                        "/api/live", json={"action": action}, headers=assistant
                    )
                    self.assertEqual(result.status_code, 403)
            manage.assert_not_called()
            for action in ("allow", "approve", "resend"):
                result = self.client.post(
                    "/api/live", json={"action": action}, headers=doctor
                )
                self.assertEqual(result.status_code, 200)
            self.assertEqual(manage.call_count, 3)

    @patch("httpx.request", side_effect=AssertionError)
    def test_matrix(self, network):
        self.assertIn("inconnu", self.run_case("unknown", "P01")["message"])
        for a, b in (("P01", "P02"), ("P02", "P01")):
            self.assertIn("non conforme", self.run_case(a, b)["message"])
            self.assertIn("remise", self.run_case(a, a)["message"])
            self.assertIn("Doublon", self.run_case(a, a)["message"])
        self.assertEqual(self.post()["count"], 2)
        self.assertEqual(self.post(live=True)["count"], 0)
        self.assertEqual(self.post({"action": "reset"})["count"], 0)
        network.assert_not_called()

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_ai_decide_evaluates_pending_reports(self):
        with closing(sqlite3.connect(clinic.SIM)) as db, db:
            record = db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,decision) "
                "VALUES('evt-ai','P01','+33600000001','1000','digest-ai','Non autorisé') "
                "RETURNING id"
            ).fetchone()[0]
        result = self.post(dict(action="ai_decide", record=record))
        self.assertFalse(result["ai_autonomous"])
        self.assertIn(str(record), result["ai_advice"])
        self.assertTrue(result["reports"][0]["review_required"])
        self.assertEqual(result["reports"][0]["decision"], "Non autorisé")
        self.assertEqual(result["deliveries"], [])

    def upload(self, pid):
        return base64.b64encode(
            HOME.joinpath(f"fixtures/ordonnance-{pid}.pdf").read_bytes()
        ).decode()

    def decision(self, p, action, **kw):
        from uuid import uuid4

        return dict(
            p,
            action=action,
            confirm=True,
            request=uuid4().hex,
            line="10002",
            reason="Test local",
            **kw,
        )

    def test_recover_uncertain(self):
        self.recover("uncertain")

    def test_recover_failed(self):
        self.recover("failed")

    def recover(self, outcome):
        state = self.post(
            dict(action="simulate", sender="P01", source="P01", outcome=outcome)
        )
        first = state["deliveries"][0]
        self.assertEqual(first["state"], outcome)
        self.assertEqual(first["stage"], "send")
        self.assertEqual(first["code"], 200 if outcome == "failed" else None)
        p = state["patients"][0]
        self.assertEqual(
            self.run_case("P01", "P01")["reports"][0]["decision"], "Doublon bloqué"
        )
        self.assertEqual(self.run_case("P01", "P02")["count"], 1)
        retry = self.decision(p, "resend", last=first["id"])
        self.post(retry, expected=400)
        retry["retry_state"] = outcome
        if outcome == "uncertain":
            self.post(retry, expected=400)
            retry["ack_duplicate"] = True
        self.post(dict(retry, phone="sim-P02"), expected=400)
        self.post(dict(retry, reason=""), expected=400)
        self.post(dict(retry, confirm=False), expected=400)
        sent = self.post(retry)
        self.assertEqual(
            [d["state"] for d in sent["deliveries"]], ["accepted", outcome]
        )
        self.post(retry, expected=400)
        self.post(dict(retry, request="a" * 32), expected=400)
        self.assertEqual(self.post()["count"], 2)
        self.assertEqual(self.post(live=True)["count"], 0)

    def test_registration_pending_review_and_resend(self):
        data = dict(action="add", id="P04", prescription=self.upload("P04"))
        p = self.post(data)["patients"][-1]
        self.assertFalse(p["authorized"])
        self.post(data, expected=400)
        self.post(dict(data, id="P05"), expected=400)
        self.post(dict(data, id="P05", prescription="bad"), expected=400)
        state = self.run_case("P04", "P04")
        self.assertIn("Non autorisé", state["message"])
        self.assertTrue(state["reports"][0]["stored"])
        p = self.post(dict(p, action="allow"))["patients"][-1]
        self.assertEqual(self.post()["count"], 0)
        first = self.decision(p, "approve", record=state["reports"][0]["id"])
        sent = self.post(first)
        self.post(first, expected=400)
        self.assertEqual(sent["count"], 1)
        resend = self.decision(p, "resend", last=sent["deliveries"][0]["id"])
        self.post(dict(resend, confirm=False), expected=400)
        self.post(dict(resend, reason=""), expected=400)
        self.assertEqual(self.post(resend)["count"], 2)
        self.post(resend, expected=400)
        self.post(dict(p, action="revoke"))
        self.post(self.decision(p, "resend", last=2), expected=400)
        self.assertEqual(self.post()["count"], 2)
        self.assertEqual(self.post(live=True)["count"], 0)

    def test_version_and_cross_patient(self):
        state = self.run_case("P01", "P01")
        old = state["patients"][0]
        new = self.post(
            dict(
                action="edit",
                id="P01",
                previous=old["phone"],
                prescription=self.upload("P01-v2"),
            )
        )
        p = new["patients"][0]
        self.assertEqual(p["version"], 2)
        self.assertFalse(p["authorized"])
        self.post(dict(old, action="allow"), expected=400)
        self.post(dict(p, action="allow"))
        self.assertIn("Doublon", self.run_case("P01", "P01")["message"])
        self.assertEqual(self.run_case("P01", "bilan-P01-v2.pdf")["count"], 2)
        self.post(
            dict(action="download", kind="chat", id="P02", record=1), expected=400
        )

    def test_review(self):
        state = self.run_case("P01", "bilan-sans-identifiant.pdf")
        self.assertIn("À vérifier", state["message"])
        item = state["reports"][0]["id"]
        self.post(
            self.decision(state["patients"][1], "approve", record=item), expected=400
        )
        self.post(dict(action="reject", record=item))
        self.post(
            self.decision(state["patients"][0], "approve", record=item), expected=400
        )
        self.assertEqual(self.post()["count"], 0)

    @patch(
        "cabinet_app.cabinet.lines", return_value=[{"id": "123456", "number": "test"}]
    )
    def test_live_registry_rechecked(self, lines):
        fallback = json.loads(os.environ["ROUTING_CONFIG"])
        p = self.post(live=True)["patients"][0]
        g = Mock()

        def download(_):
            self.post(dict(p, action="revoke"), live=True)
            return HOME.joinpath("fixtures/bilan-P01.pdf").read_bytes()

        g.download.side_effect = download
        msg = {
            "id": "1",
            "from": p["phone"],
            "type": "document",
            "document": {"id": "media", "mime_type": "application/pdf"},
        }
        handle(clinic.LIVE, fallback, fallback["doctor"], msg, g)
        g.send.assert_not_called()
        self.assertTrue(self.post()["patients"][0]["authorized"])
        p = self.post(live=True)["patients"][0]
        self.post(dict(p, action="allow"), live=True)
        self.post(dict(action="line", line="123456"), live=True)
        g.download.side_effect = None
        g.download.return_value = HOME.joinpath(
            "fixtures/bilan-P01-v2.pdf"
        ).read_bytes()
        g.send.return_value = "example"
        handle(clinic.LIVE, fallback, "123456", dict(msg, id="2"), g)
        handle(clinic.LIVE, fallback, "123456", dict(msg, id="2"), g)
        self.assertEqual(g.send.call_count, 1)
        self.assertEqual(
            g.send.call_args.args,
            (
                "123456",
                p["phone"],
                None,
                HOME.joinpath("fixtures/ordonnance-P01.pdf").read_bytes(),
            ),
        )
        from . import medical

        with closing(sqlite3.connect(clinic.LIVE)) as db, db:
            for status in ("delivered", "sent"):
                medical.update_status(
                    db,
                    "123456",
                    dict(id="example", recipient_id=p["phone"], status=status),
                )
        self.post({"action": "reset"})
        self.assertEqual(self.post(live=True)["deliveries"][0]["state"], "delivered")
