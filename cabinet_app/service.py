import json
import logging
import os
import sqlite3
import time
from contextlib import closing

from . import medical, pairing


def setup(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,state TEXT,reply TEXT);
        CREATE TABLE IF NOT EXISTS dispatch(digest TEXT PRIMARY KEY,patient TEXT,event TEXT);
        CREATE TABLE IF NOT EXISTS clinic_settings(id INTEGER PRIMARY KEY CHECK(id=1), config TEXT);
        CREATE TABLE IF NOT EXISTS clinic_log(
            seq INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
            patient TEXT, action TEXT, event TEXT);
        """)
        medical.schema(db)


def registry(db, fallback):
    record = db.execute("SELECT config FROM clinic_settings WHERE id=1").fetchone()
    return json.loads(record[0]) if record else fallback


def handle(path, cfg, line, msg, gateway):
    sender, kind = msg["from"], msg["type"]
    key = line + ":" + msg["id"]
    with closing(sqlite3.connect(path)) as db:
        cfg = registry(db, cfg)
        if not line or line != cfg["doctor"]:
            return
        if db.execute("SELECT 1 FROM events WHERE id=?", (key,)).fetchone():
            return
        if kind != "document":
            return
        doc = msg["document"]
        with db:
            db.execute("BEGIN IMMEDIATE")
            medical.migrate(db, cfg)
        raw = None
        known = db.execute("SELECT 1 FROM persons WHERE phone=?", (sender,)).fetchone()
        if known and doc.get("mime_type") == "application/pdf":
            logging.getLogger("uvicorn.error").info("PDF download started")
            raw = gateway.download(doc["id"])
        text = medical.extract(raw)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if registry(db, cfg)["doctor"] != line:
                return
            if (
                "_verified_permit" in msg
                and not db.execute(
                    """SELECT 1 FROM persons p JOIN permits a ON a.pid=p.pid
                    JOIN scoped_links l ON l.permit=a.id AND l.phone=p.phone
                    WHERE p.phone=? AND a.id=? AND a.revoked IS NULL
                    AND l.account=? AND l.line=? AND l.identity=? AND l.expires>?""",
                    (
                        sender,
                        msg["_verified_permit"],
                        os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID"),
                        line,
                        pairing.digest(msg["from_user_id"]),
                        int(time.time()),
                    ),
                ).fetchone()
            ):
                return
            job = medical.receive(db, cfg, line, sender, key, raw, text)
        medical.deliver(db, job, gateway)
        return
