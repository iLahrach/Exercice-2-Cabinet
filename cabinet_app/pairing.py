"""Temporary scoped-identity verification for the local Cabinet demo."""

import os
import secrets
import time
from hashlib import sha256

from .inbound import records, valid_id, valid_phone


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS scoped_links(
        account TEXT, line TEXT, permit INTEGER, phone TEXT, challenge TEXT UNIQUE,
        expires INTEGER, identity TEXT, ref TEXT, state TEXT, error INTEGER, PRIMARY KEY(account,line,permit),
        UNIQUE(account,line,identity))""")


def digest(value):
    return sha256(value.encode()).hexdigest()


def purge_inactive(db):
    # Release the unique identity only after its previous binding is invalid.
    db.execute(
        """DELETE FROM scoped_links WHERE expires<=? OR NOT EXISTS (
        SELECT 1 FROM permits a JOIN persons p ON p.pid=a.pid
        WHERE a.id=scoped_links.permit AND a.revoked IS NULL AND p.phone=scoped_links.phone
    )""",
        (int(time.time()),),
    )


def issue(db, line, pid):
    purge_inactive(db)
    account = os.environ["WHATSAPP_BUSINESS_ACCOUNT_ID"]
    row = db.execute(
        """SELECT p.phone,a.id FROM persons p JOIN permits a ON a.pid=p.pid
        WHERE p.pid=? AND a.revoked IS NULL""",
        (pid,),
    ).fetchone()
    if not row or not valid_phone(row[0]) or not account or not line:
        raise ValueError("Missing authorized phone")
    token = secrets.token_hex(12)
    db.execute(
        """INSERT INTO scoped_links VALUES(?,?,?,?,?,?,NULL,NULL,NULL,NULL)
        ON CONFLICT(account,line,permit) DO UPDATE SET phone=excluded.phone,
        challenge=excluded.challenge,expires=excluded.expires,identity=NULL, ref=NULL,state=NULL,error=NULL""",
        (account, line, row[1], row[0], digest(token), int(time.time()) + 600),
    )
    return row[0], token


def resolve(db, line, value, msg):
    account = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID")
    uid = msg.get("from_user_id")
    if not account or not valid_id(uid) or not valid_id(msg.get("id")):
        return None
    contacts = value.get("contacts")
    if (
        not isinstance(contacts, list)
        or len(contacts) != 1
        or not isinstance(contacts[0], dict)
        or contacts[0].get("user_id") != uid
    ):
        return None
    identity = digest(uid)
    now = int(time.time())
    query = """SELECT l.phone,l.permit FROM scoped_links l
        JOIN permits a ON a.id=l.permit AND a.revoked IS NULL
        JOIN persons p ON p.pid=a.pid AND p.phone=l.phone
        WHERE l.account=? AND l.line=? AND l.expires>?"""
    if msg.get("type") == "text":
        text = msg.get("text")
        code = text.get("body") if isinstance(text, dict) else None
        if not isinstance(code, str) or len(code.strip()) != 24:
            return None
        row = db.execute(
            query + " AND l.challenge=?", (account, line, now, digest(code.strip()))
        ).fetchone()
        if (
            row
            and msg.get("from", row[0]) == row[0]
            and contacts[0].get("wa_id", row[0]) == row[0]
        ):
            purge_inactive(db)
            db.execute(
                """UPDATE OR IGNORE scoped_links SET identity=?,challenge=NULL,expires=?
                WHERE account=? AND line=? AND permit=?""",
                (identity, now + 3600, account, line, row[1]),
            )
        return None
    row = db.execute(
        query + " AND l.identity=?", (account, line, now, identity)
    ).fetchone()
    if row and contacts[0].get("wa_id", row[0]) == row[0]:
        return row
    return None


def observe(db, line, value):
    for status in records(value, "statuses"):
        if not valid_id(status.get("id")) or status.get("status") not in (
            "sent",
            "delivered",
            "read",
            "failed",
        ):
            continue
        errors = records(status, "errors")
        code = errors[0].get("code") if errors else None
        db.execute(
            """UPDATE scoped_links SET state=?,error=? WHERE account=? AND line=? AND ref=?
          AND (state IS NULL OR state='sent' OR (state='delivered' AND ?='read'))""",
            (
                status["status"],
                code if type(code) is int and 0 < code < 10000000 else None,
                os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID"),
                line,
                digest(status["id"]),
                status["status"],
            ),
        )


def messages(db, line, value):
    observe(db, line, value)
    result = []
    for msg in records(value, "messages"):
        if msg.get("type") == "text":
            resolve(db, line, value, msg)
        elif msg.get("type") == "document":
            if "from" not in msg:
                match = resolve(db, line, value, msg)
                if match:
                    phone, permit = match
                    msg = {**msg, "from": phone, "_verified_permit": permit}
                elif "_verified_permit" in msg:
                    continue
            elif "_verified_permit" in msg:
                continue
            result.append(msg)
    return {"messages": result}


def main():
    """Operator-only local command. Never invoked by the public webhook."""
    import argparse
    import sqlite3
    from contextlib import closing

    from dotenv import load_dotenv

    from whatsapp import Gateway

    from .service import registry
    from .settings import DATA, HOME, config

    parser = argparse.ArgumentParser()
    parser.add_argument("patient")
    parser.add_argument("--send", action="store_true", required=True)
    args = parser.parse_args()
    load_dotenv(HOME / ".env", encoding="utf-8-sig")
    with closing(
        sqlite3.connect((DATA / "dispatch.db").as_uri() + "?mode=rw", uri=True)
    ) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            schema(db)
            line = registry(db, config())["doctor"]
            phone, token = issue(db, line, args.patient)
        try:
            ref = Gateway().send(
                line,
                phone,
                "Vérification WhatsApp de démonstration. Si vous avez demandé ce test, répondez uniquement avec le code ci-dessous dans cette conversation sous 10 minutes. Ne le partagez pas.\n\n"
                + token,
                None,
            )
        except Exception:  # noqa: BLE001 -- invalidate even an ambiguous send without exposing secrets
            with db:
                db.execute(
                    "DELETE FROM scoped_links WHERE challenge=?", (digest(token),)
                )
            raise SystemExit("Envoi non confirmé. Code invalidé.") from None
        with db:
            db.execute(
                "UPDATE scoped_links SET ref=? WHERE challenge=?",
                (digest(ref), digest(token)),
            )
        print("Demande acceptée par Meta. En attente de la réponse WhatsApp.")


if __name__ == "__main__":
    main()
