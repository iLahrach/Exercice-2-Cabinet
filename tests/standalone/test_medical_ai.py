"""Tests for the autonomous AI decision path in medical.receive().

Covers the AI_AUTONOMOUS branch (approve/reject/hold validated against the
doctor's prerequisites), the advisory-only fallback, and apply_ai_decision().
"""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from cabinet_app import medical
from cabinet_app.ai.decider import HOLD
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
    def test_autonomous_approve_becomes_traite(self):
        with self._connect() as db, db:
            seed(db)
            self._receive(db, "evt-approve", REPORT_TEXT)
            decision = db.execute(
                "SELECT decision FROM inbox WHERE pid='P01'"
            ).fetchone()[0]
            self.assertEqual(decision, "Traité")
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("IA" in action for action in actions))

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_autonomous_override_refused_when_unsafe(self):
        with self._connect() as db, db:
            seed(db)
            db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,pdf,decision) "
                "VALUES('evt-dup','P01','+33600000001','1000',?,NULL,'À vérifier')",
                (sha256(RAW_PDF).hexdigest(),),
            )
            self._receive(db, "evt-unsafe", REPORT_TEXT)
            decision = db.execute(
                "SELECT decision FROM inbox WHERE pid='P01' ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
            self.assertEqual(decision, "Doublon bloqué")
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("override refusé" in action for action in actions))

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_autonomous_hold_keeps_pending(self):
        with self._connect() as db, db:
            seed(db)
            # One patient id, no bilan keyword -> deterministic "À vérifier".
            self._receive(db, "evt-hold", "P01 compte rendu")
            decision = db.execute(
                "SELECT decision FROM inbox WHERE pid='P01'"
            ).fetchone()[0]
            self.assertEqual(decision, HOLD)

    @patch.dict(os.environ, AI_AUTONOMOUS="1", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_autonomous_reject_without_permit(self):
        with self._connect() as db, db:
            seed(db, with_permit=False)
            self._receive(db, "evt-reject", REPORT_TEXT)
            decision = db.execute(
                "SELECT decision FROM inbox WHERE pid='P01'"
            ).fetchone()[0]
            self.assertEqual(decision, "Rejeté")
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("rejeté" in action.lower() for action in actions))

    @patch.dict(os.environ, AI_AUTONOMOUS="0", AI_ENABLED="1", AI_PROVIDER="mock")
    def test_advisory_only_strips_and_logs(self):
        with self._connect() as db, db:
            seed(db)
            self._receive(db, "evt-advise", REPORT_TEXT)
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("IA: bilan" in action for action in actions))

    @patch.dict(os.environ, AI_ENABLED="0", clear=False)
    def test_ai_disabled_deterministic_prevails(self):
        with self._connect() as db, db:
            seed(db)
            self._receive(db, "evt-plain", REPORT_TEXT)
            decision = db.execute(
                "SELECT decision FROM inbox WHERE pid='P01'"
            ).fetchone()[0]
            self.assertEqual(decision, "Traité")

    def test_receive_ignores_duplicate_event(self):
        with patch.dict(os.environ, AI_ENABLED="0", clear=False):
            with self._connect() as db, db:
                seed(db)
                self._receive(db, "evt-twice", REPORT_TEXT)
                first = db.execute(
                    "SELECT state FROM events WHERE id='evt-twice'"
                ).fetchone()[0]
                self._receive(db, "evt-twice", REPORT_TEXT)
                second = db.execute(
                    "SELECT state FROM events WHERE id='evt-twice'"
                ).fetchone()[0]
                self.assertEqual(first, second)

    def test_receive_pdf_invalid_when_text_none(self):
        with patch.dict(os.environ, AI_ENABLED="0", clear=False):
            with self._connect() as db, db:
                seed(db)
                self._receive(db, "evt-none", None)
                decision = db.execute(
                    "SELECT decision FROM inbox WHERE pid='P01'"
                ).fetchone()[0]
                self.assertEqual(decision, "PDF invalide")

    def test_receive_new_authorization_required_when_delivery_exists(self):
        with patch.dict(os.environ, AI_ENABLED="0", clear=False):
            with self._connect() as db, db:
                seed(db)
                db.execute(
                    "INSERT INTO deliveries(event,pid,rxid,permit,kind,line,recipient) "
                    "VALUES('evt-d','P01',1,1,'manual','1000','+33600000001')"
                )
                self._receive(db, "evt-newauth", REPORT_TEXT)
                decision = db.execute(
                    "SELECT decision FROM inbox WHERE pid='P01'"
                ).fetchone()[0]
                self.assertEqual(decision, "Nouvelle autorisation requise")

    def test_apply_ai_decision_reject(self):
        with self._connect() as db, db:
            seed(db)
            cur = db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,decision) "
                "VALUES('evt-r','P01','+33600000001','1000','digest-r','À vérifier')"
            )
            rid = cur.lastrowid
            result = medical.apply_ai_decision(
                db, rid, "reject", "P01", "line", "evt-r"
            )
            self.assertIsNone(result)
            self.assertEqual(
                db.execute("SELECT decision FROM inbox WHERE id=?", (rid,)).fetchone()[
                    0
                ],
                "Rejeté",
            )
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("rejeté" in action.lower() for action in actions))

    def test_apply_ai_decision_hold(self):
        with self._connect() as db, db:
            seed(db)
            cur = db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,decision) "
                "VALUES('evt-h','P01','+33600000001','1000','digest-h','Non autorisé')"
            )
            rid = cur.lastrowid
            result = medical.apply_ai_decision(db, rid, "hold", "P01", "line", "evt-h")
            self.assertIsNone(result)
            self.assertEqual(
                db.execute("SELECT decision FROM inbox WHERE id=?", (rid,)).fetchone()[
                    0
                ],
                "Non autorisé",
            )
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("retenu" in action for action in actions))

    def test_apply_ai_decision_approve_without_valid_permit(self):
        with self._connect() as db, db:
            seed(db)
            db.execute("UPDATE permits SET revoked=CURRENT_TIMESTAMP")
            cur = db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,decision) "
                "VALUES('evt-a2','P01','+33600000001','1000','digest-a2','Non autorisé')"
            )
            rid = cur.lastrowid
            db.execute("INSERT INTO events VALUES('evt-a2','ignored',NULL)")
            result = medical.apply_ai_decision(
                db, rid, "approve", "P01", "line", "evt-a2"
            )
            self.assertIsNone(result)
            self.assertEqual(
                db.execute("SELECT decision FROM inbox WHERE id=?", (rid,)).fetchone()[
                    0
                ],
                "Rejeté",
            )
            actions = [row[0] for row in db.execute("SELECT action FROM clinic_log")]
            self.assertTrue(any("aucun permis valide" in action for action in actions))

    def test_apply_ai_decision_approve_with_valid_permit(self):
        with self._connect() as db, db:
            seed(db)
            cur = db.execute(
                "INSERT INTO inbox(event,pid,sender,line,digest,decision) "
                "VALUES('evt-a3','P01','+33600000001','1000','digest-a3','Non autorisé')"
            )
            rid = cur.lastrowid
            db.execute("INSERT INTO events VALUES('evt-a3','ignored',NULL)")
            result = medical.apply_ai_decision(
                db, rid, "approve", "P01", "line", "evt-a3"
            )
            self.assertIsNotNone(result)
            self.assertEqual(
                db.execute("SELECT decision FROM inbox WHERE id=?", (rid,)).fetchone()[
                    0
                ],
                "Traité",
            )
            delivery = db.execute(
                "SELECT 1 FROM deliveries WHERE report=?", (rid,)
            ).fetchone()
            self.assertIsNotNone(delivery)
