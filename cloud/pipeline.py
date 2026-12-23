"""Durable receipt, publication and domain-specific consumers."""

import json
import os
from hashlib import sha256
from uuid import uuid4

from cabinet_app import medical
from cloud import transport
from cloud.db import connect
from whatsapp import Gateway


def routing():
    line = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
    if not line.isdigit():
        raise ValueError("Missing WhatsApp line")
    return {line: "dispatch"}


def queue(db, event, channel, body):
    db.execute(
        """INSERT INTO outbox(token,event,channel,body) VALUES(?,?,?,?::jsonb)
                 ON CONFLICT(event) DO NOTHING""",
        (uuid4(), event, channel, json.dumps(body)),
    )


def ingest(payload):
    routes = routing()
    for entry in payload.get("entry", []):
        for change in entry["changes"]:
            value = change["value"]
            line = value.get("metadata", {}).get("phone_number_id")
            domain = routes.get(line)
            if not domain:
                continue
            with connect(domain) as db, db:
                for msg in value.get("messages", []):
                    if msg["type"] not in (("document",)):
                        continue
                    channel = line + ":" + msg["from"]
                    # Serialize admission so sequence order agrees with commit order.
                    db.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(?,0))",
                        (channel,),
                    )
                    queue(
                        db, line + ":" + msg["id"], channel, {"line": line, "msg": msg}
                    )
                if domain == "dispatch":
                    for status in value.get("statuses", []):
                        event = (
                            "status:"
                            + sha256(
                                json.dumps([line, status], sort_keys=True).encode()
                            ).hexdigest()
                        )
                        queue(
                            db,
                            event,
                            line + ":" + status["recipient_id"],
                            {"line": line, "status": status},
                        )


def publish(domain, submit=transport.enqueue):
    # Only the head of each conversation may be scheduled. Recover lost tasks
    # after 15 minutes. Stop after three publication cycles for operator review.
    with connect(domain) as db:
        for _ in range(12):
            with db:
                row = db.execute("""SELECT token,attempts FROM outbox o WHERE finished IS NULL
                    AND attempts<3 AND (published IS NULL OR published<now()-interval '15 minutes')
                    AND NOT EXISTS (SELECT FROM outbox prev WHERE prev.channel=o.channel
                      AND prev.seq<o.seq AND prev.finished IS NULL)
                    ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
                if not row:
                    break
                token, attempt = row
                submit(domain, token, attempt)
                db.execute(
                    "UPDATE outbox SET published=now(),attempts=attempts+1 WHERE token=?",
                    (token,),
                )
        return db.execute("""SELECT count(*) FROM outbox WHERE finished IS NULL
                           AND created<now()-interval '10 minutes'""").fetchone()[0]


def dispatch(db, event, body, gateway):
    line = body["line"]
    if "status" in body:
        with db:
            medical.update_status(db, line, body["status"])
            if body["status"].get("status") == "failed":
                print(
                    json.dumps(
                        {
                            "severity": "ERROR",
                            "event": "delivery_error",
                            "domain": "dispatch",
                        }
                    ),
                    flush=True,
                )
        return
    if "manual" in body:
        # Approval references the exact version and recipient at decision time.
        row = db.execute(
            """SELECT d.recipient,r.pdf FROM deliveries d
            JOIN persons p ON p.pid=d.pid AND p.phone=d.recipient
            JOIN permits a ON a.id=d.permit AND a.rxid=d.rxid AND a.revoked IS NULL
            JOIN rx r ON r.id=d.rxid AND r.pid=p.pid
            WHERE d.event=? AND d.line=?""",
            (event, line),
        ).fetchone()
        if not row:
            db.execute("UPDATE events SET state='failed' WHERE id=?", (event,))
            return
        job = (event, line, *row)
    else:
        msg = body["msg"]
        sender = msg["from"]
        doc = msg["document"]
        known = db.execute("SELECT 1 FROM persons WHERE phone=?", (sender,)).fetchone()
        raw = (
            gateway.download(doc["id"])
            if known and doc.get("mime_type") == "application/pdf"
            else None
        )
        text = medical.extract(raw)
        with db:
            job = medical.receive(db, {}, line, sender, event, raw, text)
    if job:
        try:
            pdf = transport.prescription(job[3])
        except Exception:
            with db:
                medical.record_error(db, event, "upload", None, {}, "storage", "failed")
            raise
        medical.deliver(db, (*job[:3], pdf), gateway)


def work(domain, token, gateway=None):
    with connect(domain) as db:
        # Session lock spans commits and the network call. Closing the connection
        # releases it even when the process dies. Cabinet mutations use the same lock.
        row = db.execute(
            "SELECT channel FROM outbox WHERE token=? AND finished IS NULL", (token,)
        ).fetchone()
        if not row:
            return
        key = "cabinet"
        db.execute("SELECT pg_advisory_lock(hashtextextended(?,1))", (key,))
        row = db.execute(
            """SELECT event,body FROM outbox o WHERE token=? AND finished IS NULL
            AND NOT EXISTS (SELECT FROM outbox prev WHERE prev.channel=o.channel
            AND prev.seq<o.seq AND prev.finished IS NULL)""",
            (token,),
        ).fetchone()
        if not row:
            return
        event, body = row
        if routing().get(body["line"]) != domain:
            raise ValueError("Line changed")
        prior = db.execute("SELECT state FROM events WHERE id=?", (event,)).fetchone()
        if prior and prior[0] == "sending":
            # A crash may have happened after Meta accepted the request.
            db.execute("UPDATE events SET state='uncertain' WHERE id=?", (event,))
            print(
                json.dumps(
                    {"event": "delivery_error", "severity": "ERROR", "domain": domain}
                ),
                flush=True,
            )
        elif not prior or prior[0] == "queued":
            if prior:
                db.execute("UPDATE events SET state='sending' WHERE id=?", (event,))
            dispatch(db, event, body, gateway or Gateway())
        db.execute("UPDATE outbox SET finished=now(),body=NULL WHERE token=?", (token,))
