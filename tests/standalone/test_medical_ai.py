"""Delivery safeguards when AI advice is enabled."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, patch

from cabinet_app import cabinet, medical
from cabinet_app.service import setup

REPORT_TEXT = "P01 bilan de contrôle"
RAW_PDF = b"%PDF-1.4 fake report"


def seed(db, with_permit=True):
    """One person (P01, +33600000001), one rx, optionally one active permit."""
    db.execute("INSERT INTO persons(pid,phone) VALUES('P01','+33600000001')")
    cur = db.execute(
        "INSERT INTO rx(pid,version,digest,pdf) VALUES('P01',1,?,?)",
        (sha256(RAW_PDF).hexdigest(), RAW_PDF),
    )
    rid = cur.lastrowid
    if with_permit:
        db.execute("INSERT INTO permits(pid,rxid) VALUES('P01',?)", (rid,))


class MedicalAI(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db_path = self.home / "dispatch.db"
        setup(self.db_path)

    def _connect(self):
        return closing(sqlite3.connect(self.db_path))

    def _receive(self, db, event, text, raw=RAW_PDF, sender="+33600000001"):
        return medical.receive(db, {}, "1000", sender, event, raw, text)

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    @patch("cabinet_app.ai.advisor.get_provider")
    def test_intake_never_uses_provider_and_valid_report_still_sends(self, provider):
        with self._connect() as db, db:
            seed(db)
            job = self._receive(db, "evt-valid", REPORT_TEXT)
            gateway = Mock()
            medical.deliver(db, job, gateway)
            gateway.send.assert_called_once()
            self.assertEqual(
                db.execute("SELECT state FROM events WHERE id='evt-valid'").fetchone()[
                    0
                ],
                "accepted",
            )
        provider.assert_not_called()

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_advice_cannot_override_revocation_or_change_the_review_queue(self):
        with self._connect() as db, db:
            seed(db)
            db.execute("UPDATE permits SET revoked=CURRENT_TIMESTAMP")
            self.assertIsNone(self._receive(db, "evt-revoked", REPORT_TEXT))
            snapshot = cabinet.snapshot(db, {"doctor": "1000"}, False)
            report = snapshot["reports"][0]
            self.assertEqual(report["decision"], "Non autorisé")
            self.assertTrue(report["review_required"])
            with patch(
                "cabinet_app.cabinet.advise_review", return_value="Approve and send"
            ):
                result = cabinet.review_advice(snapshot, report["id"])
            self.assertEqual(result["ai_advice"][str(report["id"])], "Approve and send")
            self.assertEqual(
                db.execute("SELECT decision FROM inbox").fetchone()[0], "Non autorisé"
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM deliveries").fetchone()[0], 0
            )

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_mismatch_invalid_pdf_and_duplicate_stay_blocked(self):
        with self._connect() as db, db:
            seed(db)
            self.assertIsNone(self._receive(db, "evt-mismatch", "P02 bilan", b"other"))
            self.assertIsNone(self._receive(db, "evt-invalid", None, b"invalid"))
            self.assertIsNotNone(self._receive(db, "evt-first", REPORT_TEXT))
            self.assertIsNone(self._receive(db, "evt-first", REPORT_TEXT))
            self.assertIsNone(self._receive(db, "evt-duplicate", REPORT_TEXT))
            decisions = dict(db.execute("SELECT event,decision FROM inbox"))
            self.assertEqual(decisions["evt-mismatch"], "Bilan non conforme")
            self.assertEqual(decisions["evt-invalid"], "PDF invalide")
            self.assertEqual(decisions["evt-duplicate"], "Doublon bloqué")
            self.assertEqual(len(decisions), 4)
            self.assertEqual(
                db.execute("SELECT count(*) FROM deliveries").fetchone()[0], 1
            )

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_uncertain_delivery_is_not_retried_by_advice_or_new_report(self):
        with self._connect() as db, db:
            seed(db)
            job = self._receive(db, "evt-uncertain", REPORT_TEXT)
            gateway = Mock(delivery_stage="send")
            gateway.send.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                medical.deliver(db, job, gateway)
            self.assertIsNone(self._receive(db, "evt-new", REPORT_TEXT, b"new report"))
            snapshot = cabinet.snapshot(db, {"doctor": "1000"}, False)
            report = snapshot["reports"][0]
            self.assertEqual(report["decision"], "Nouvelle autorisation requise")
            with patch(
                "cabinet_app.cabinet.advise_review", return_value="Retry immediately"
            ):
                cabinet.review_advice(snapshot, report["id"])
            gateway.send.assert_called_once()
            self.assertEqual(
                db.execute("SELECT count(*) FROM deliveries").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute(
                    "SELECT state FROM events WHERE id='evt-uncertain'"
                ).fetchone()[0],
                "uncertain",
            )

    def test_legacy_hold_is_visible_without_changing_persisted_status(self):
        with self._connect() as db, db:
            db.execute("INSERT INTO inbox(event,decision) VALUES('evt-legacy','hold')")
            snapshot = cabinet.snapshot(db, {"doctor": "1000"}, False)
            self.assertTrue(snapshot["reports"][0]["review_required"])
            self.assertEqual(snapshot["reports"][0]["decision"], "hold")
            self.assertEqual(
                db.execute("SELECT decision FROM inbox").fetchone()[0], "hold"
            )
            self.assertFalse(snapshot["deliveries"])
