"""Clinic read models, doctor decisions, and local delivery adapter."""

import base64
import os
import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import HTTPException, Response

from . import medical
from .ai.advisor import REVIEW_REASONS, advise_review
from .service import handle

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def require(condition, detail):
    if not condition:
        raise HTTPException(400, detail)


def decode(value):
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise HTTPException(400, "Fichier incorrect.") from None
    require(
        0 < len(raw) <= medical.LIMIT and raw.startswith(b"%PDF-"),
        "PDF attendu, 2 Mo maximum.",
    )
    return raw


def query(db, sql, args=()):
    cur = db.execute(sql, args)
    names = [column[0] for column in cur.description]
    return [dict(zip(names, row, strict=False)) for row in cur]


def snapshot(db, cfg, sim):
    people = query(
        db,
        """SELECT p.pid AS id,p.phone,p.name,r.id AS rx,r.version,r.digest,
        a.id AS permit, a.id IS NOT NULL AS authorized
        FROM persons p LEFT JOIN rx r ON r.pid=p.pid AND r.version=(
        SELECT max(version) FROM rx WHERE pid=p.pid)
        LEFT JOIN permits a ON a.rxid=r.id AND a.revoked IS NULL ORDER BY p.pid""",
    )
    records = query(
        db,
        """SELECT id,pid,decision,created, pdf IS NOT NULL AS stored,
        substr(digest,1,12) AS fingerprint FROM inbox ORDER BY id DESC""",
    )
    for report in records:
        report["review_required"] = report["decision"] in REVIEW_REASONS
    versions = query(
        db,
        "SELECT id,pid,version,created,substr(digest,1,12) AS fingerprint FROM rx ORDER BY id DESC",
    )
    sends = query(
        db,
        """SELECT d.id,d.pid,d.rxid,d.permit,d.kind,d.reason,d.created,d.report,e.state,
             x.stage,x.http,x.code,x.subcode,x.category,
             d.recipient=p.phone AS same_phone,d.line=? AS same_line
             FROM deliveries d JOIN events e ON e.id=d.event JOIN persons p ON p.pid=d.pid
             LEFT JOIN delivery_errors x ON x.event=d.event
             ORDER BY d.id DESC""",
        (cfg["doctor"],),
    )
    logs = db.execute("""SELECT stamp,patient,action,state FROM clinic_log
        LEFT JOIN events ON event=events.id ORDER BY seq DESC LIMIT 100""").fetchall()
    for p in people:
        p["authorized"] = bool(p["authorized"])
        p["status"] = next(
            (d["state"] for d in sends if d["rxid"] == p["rx"]), "pending"
        )
    return dict(
        sim=sim,
        doctor=cfg["doctor"],
        patients=people,
        logs=logs,
        count=len(sends),
        reports=records,
        versions=versions,
        deliveries=sends,
        samples=sorted(f.name for f in FIXTURES.glob("bilan-*.pdf")) if sim else [],
    )


def review_advice(snapshot, record):
    require(type(record) is int, "Sélectionnez un bilan à examiner.")
    report = next((item for item in snapshot["reports"] if item["id"] == record), None)
    if report is None or report["decision"] not in REVIEW_REASONS:
        raise HTTPException(400, "Ce bilan ne requiert plus de revue.")
    advice = advise_review(report["decision"])
    return dict(
        snapshot,
        ai_enabled=True,
        ai_autonomous=False,
        ai_advice={str(record): advice} if advice else {},
        message="Conseil disponible."
        if advice
        else "Conseil indisponible. La revue manuelle reste possible.",
    )


class LocalOutbox:
    def __init__(self, raw=None, outcome=None):
        self.outcome = outcome
        self.raw = raw
        self.delivery = None

    def download(self, media_id):
        return self.raw

    def send(self, line, sender, reply, pdf):
        self.delivery_stage = "send"
        if self.outcome == "uncertain":
            raise TimeoutError
        if self.outcome == "failed":
            httpx.Response(
                403,
                json={"error": {"code": 200}},
                request=httpx.Request("POST", "https://simulation.invalid"),
            ).raise_for_status()
        self.delivery = (sender, sha256(pdf).hexdigest())


def simulate(path, db, cfg, data):
    who = data["sender"]
    row = db.execute("SELECT phone FROM persons WHERE pid=?", (who,)).fetchone()
    require(row or who == "unknown", "Expéditeur introuvable.")
    sender = row[0] if row else "unknown"
    if data.get("file"):
        raw = decode(data["file"])
    else:
        source = data["source"]
        if re.fullmatch(r"P\d{2,6}", source):
            source = "bilan-" + source + ".pdf"
        require(
            source in [p.name for p in FIXTURES.glob("bilan-*.pdf")],
            "Bilan inconnu.",
        )
        raw = (FIXTURES / source).read_bytes()
    outbox = LocalOutbox(raw, data.get("outcome"))
    mid = uuid4().hex
    try:
        handle(
            path,
            cfg,
            cfg["doctor"],
            {
                "from": sender,
                "type": "document",
                "id": mid,
                "document": {"mime_type": "application/pdf", "id": mid},
            },
            outbox,
        )
    except (TimeoutError, httpx.HTTPStatusError):
        if outbox.outcome not in ("failed", "uncertain"):
            raise
        return "Aucun envoi confirmé. Consultez l’historique des envois."
    row = db.execute(
        "SELECT decision FROM inbox WHERE event=?", (cfg["doctor"] + ":" + mid,)
    ).fetchone()
    if outbox.delivery:
        expected = db.execute(
            "SELECT digest FROM rx WHERE pid=? ORDER BY version DESC LIMIT 1", (who,)
        ).fetchone()
        require(outbox.delivery == (sender, expected[0]), "Destinataire incorrect.")
        return f"Ordonnance {who} remise à {who} dans la boîte locale."
    return row[0] + " · Aucun PDF transmis."


def lines():
    from whatsapp import Gateway

    try:
        data = Gateway().graph(
            "GET",
            os.environ["WHATSAPP_BUSINESS_ACCOUNT_ID"]
            + "/phone_numbers?fields=id,display_phone_number&limit=100",
        )
        return [
            {"id": r["id"], "number": r["display_phone_number"]} for r in data["data"]
        ]
    except (KeyError, httpx.HTTPError, ValueError):
        raise HTTPException(
            400,
            "Connexion Meta impossible. Vérifiez le jeton et le compte professionnel.",
        ) from None


def document(db, data, sim):
    kind = data["kind"]
    if kind == "inbox":
        row = db.execute(
            "SELECT pdf,digest FROM inbox WHERE id=?", (data["record"],)
        ).fetchone()
    elif kind == "chat":
        require(sim, "Simulation uniquement.")
        row = db.execute(
            """SELECT r.pdf,r.digest FROM deliveries d JOIN rx r ON d.rxid=r.id
            JOIN events e ON d.event=e.id WHERE d.id=? AND d.pid=? AND e.state='accepted'""",
            (data["record"], data["id"]),
        ).fetchone()
    else:
        require(kind == "rx", "Document inconnu.")
        row = db.execute(
            "SELECT pdf,digest FROM rx WHERE id=? AND pid=?",
            (data["record"], data["id"]),
        ).fetchone()
    require(
        row and row[0] and sha256(row[0]).hexdigest() == row[1], "PDF indisponible."
    )
    return Response(
        row[0],
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="document.pdf"'},
    )


def edit(db, sim, data):
    pid = data["id"]
    require(re.fullmatch(r"P[0-9]{2,6}", pid), "Identifiant attendu de P01 à P999999.")
    old = db.execute("SELECT phone FROM persons WHERE pid=?", (pid,)).fetchone()
    require(
        bool(old) == (data["action"] == "edit"),
        "Patient introuvable ou identifiant déjà utilisé.",
    )
    phone = (
        (old[0] if old else "sim-" + pid)
        if sim
        else data["phone"].strip().removeprefix("+")
    )
    require(
        sim or re.fullmatch(r"[1-9][0-9]{7,14}", phone), "Numéro international requis."
    )
    name = data.get("name", "").strip()[:80]
    if old:
        require(data.get("previous") == old[0], "Ce numéro a changé. Actualisez.")
        db.execute("UPDATE persons SET name=?, phone=? WHERE pid=?", (name, phone, pid))
        if old[0] != phone:
            medical.revoke(db, pid)
        medical.log(db, pid, "Dossier modifié")
    else:
        db.execute("INSERT INTO persons VALUES(?,?,?)", (pid, phone, name))
        medical.log(db, pid, "Dossier créé")
    if data.get("prescription"):
        pdf = decode(data["prescription"])
        text = medical.extract(pdf)
        require(
            text is not None and not re.search(r"\bbilan fictif\b", text, re.I),
            "Ordonnance PDF attendue.",
        )
        require(
            medical.identifiers(text) in (set(), {pid}),
            "Identifiant incompatible avec le patient.",
        )
        version = db.execute(
            "SELECT coalesce(max(version),0)+1 FROM rx WHERE pid=?", (pid,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO rx(pid,version,digest,pdf) VALUES(?,?,?,?)",
            (pid, version, sha256(pdf).hexdigest(), pdf),
        )
        medical.revoke(db, pid)
        medical.log(db, pid, f"Ordonnance V{version} · à autoriser")


def manage(db, cfg, data):
    action = data["action"]
    pid = data["id"]
    person = db.execute("SELECT phone FROM persons WHERE pid=?", (pid,)).fetchone()
    require(
        person and person[0] == data.get("phone"), "Destinataire modifié. Actualisez."
    )
    phone = person[0]
    row = db.execute(
        """SELECT r.id,a.id FROM rx r LEFT JOIN permits a ON r.id=a.rxid
           AND a.revoked IS NULL WHERE r.pid=? ORDER BY r.version DESC LIMIT 1""",
        (pid,),
    ).fetchone()
    require(
        row and row[0] == data.get("rx") and row[1] == data.get("permit"),
        "Version ou autorisation obsolète.",
    )
    rid, aid = row
    if action == "allow":
        require(not aid, "Déjà autorisée.")
        medical.activate(db, pid, rid)
        medical.log(db, pid, "Autorisation accordée")
        return
    require(aid, "Autorisation requise.")
    if action == "revoke":
        medical.revoke(db, pid)
        medical.log(db, pid, "Autorisation révoquée")
        return
    line = cfg["doctor"]
    require(
        line and data.get("line") == line and data.get("confirm") is True,
        "Confirmez le numéro et la ligne.",
    )
    reason = data["reason"].strip()
    require(3 <= len(reason) <= 160, "Motif obligatoire, 3 à 160 caractères.")
    require(re.fullmatch(r"[a-f0-9]{32}", data["request"]), "Référence manquante.")
    event = "doctor:" + data["request"]
    require(
        not db.execute("SELECT 1 FROM events WHERE id=?", (event,)).fetchone(),
        "Demande déjà enregistrée.",
    )
    previous = db.execute(
        """SELECT d.report,e.state,
             d.line,d.recipient,d.id FROM deliveries d
        JOIN events e ON e.id=d.event WHERE d.rxid=? ORDER BY d.id DESC LIMIT 1""",
        (rid,),
    ).fetchone()
    if action == "resend":
        require(
            previous
            and previous[1]
            in ("accepted", "sent", "delivered", "read", "failed", "uncertain")
            and previous[2:4] == (line, phone)
            and previous[4] == data["last"],
            "Renvoi impossible. Contrôlez la dernière transmission et le destinataire.",
        )
        if previous[1] in ("failed", "uncertain"):
            require(
                data.get("retry_state") == previous[1],
                "Actualisez le statut avant de réessayer.",
            )
            if previous[1] == "uncertain":
                require(
                    data.get("ack_duplicate") is True,
                    "Confirmez le risque de double envoi.",
                )
            medical.log(db, pid, "Nouvel essai confirmé · " + previous[1], event)
        else:
            require(not data.get("retry_state"), "Statut modifié. Actualisez.")
        report = previous[0]
        kind = "resend"
    else:
        require(
            action == "approve" and not previous,
            "Déposez une nouvelle version ou utilisez le renvoi.",
        )
        report = data["record"]
        item = db.execute(
            "SELECT pid,sender,line,decision FROM inbox WHERE id=?", (report,)
        ).fetchone()
        require(
            item
            and item[:3] == (pid, phone, line)
            and item[3]
            in ("Non autorisé", "À vérifier", "Nouvelle autorisation requise"),
            "Bilan incompatible ou déjà traité.",
        )
        kind = "manual"
    return medical.claim(db, pid, line, phone, event, rid, aid, report, kind, reason)
