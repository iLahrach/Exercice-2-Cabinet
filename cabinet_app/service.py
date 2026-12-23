import json
import logging
import sqlite3
from contextlib import closing

from . import medical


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
            job = medical.receive(db, cfg, line, sender, key, raw, text)
        medical.deliver(db, job, gateway)
        return
