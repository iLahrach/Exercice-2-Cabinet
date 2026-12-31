"""Fictional clinic workflow. Caller owns the SQLite transaction."""

import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import httpx
from pypdf import PdfReader

from .ai.classifier import classify_with_ai
from .ai.config import ai_autonomous, ai_enabled
from .ai.decider import (
    APPROVE,
    HOLD,
    NONE,
    REJECT,
    decide_for_report,
)
from .ai.guardrails import strip_identifiers

LIMIT = 2_000_000


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS persons(
      pid TEXT PRIMARY KEY, phone TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS rx(
      id INTEGER PRIMARY KEY, pid TEXT NOT NULL REFERENCES persons(pid),
      version INTEGER NOT NULL, digest TEXT UNIQUE NOT NULL, pdf BLOB NOT NULL,
      created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(pid,version));
    CREATE TABLE IF NOT EXISTS permits(
      id INTEGER PRIMARY KEY, pid TEXT NOT NULL REFERENCES persons(pid),
      rxid INTEGER NOT NULL REFERENCES rx(id), granted TEXT DEFAULT CURRENT_TIMESTAMP, revoked TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS single_active ON permits(pid) WHERE revoked IS NULL;
    CREATE TABLE IF NOT EXISTS inbox(
      id INTEGER PRIMARY KEY, event TEXT UNIQUE NOT NULL, pid TEXT, sender TEXT, line TEXT,
      digest TEXT, pdf BLOB, decision TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS inbox_lookup ON inbox(pid,digest);
    CREATE TABLE IF NOT EXISTS deliveries(
      id INTEGER PRIMARY KEY, event TEXT UNIQUE NOT NULL, pid TEXT NOT NULL,
      rxid INTEGER NOT NULL REFERENCES rx(id), permit INTEGER NOT NULL REFERENCES permits(id),
      report INTEGER REFERENCES inbox(id), kind TEXT NOT NULL, reason TEXT,
      line TEXT, recipient TEXT, meta TEXT UNIQUE, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE UNIQUE INDEX IF NOT EXISTS one_primary ON deliveries(permit) WHERE kind!='resend';
    CREATE UNIQUE INDEX IF NOT EXISTS one_report ON deliveries(report) WHERE kind!='resend';
    CREATE TABLE IF NOT EXISTS delivery_errors(
        event TEXT PRIMARY KEY REFERENCES deliveries(event) ON DELETE CASCADE,
        stage TEXT, http INTEGER, code INTEGER, subcode INTEGER, category TEXT);
    CREATE TABLE IF NOT EXISTS clinic_version(id INTEGER PRIMARY KEY);
    """)


def log(db, pid, action, event=None):
    db.execute(
        "INSERT INTO clinic_log(patient,action,event) VALUES(?,?,?)",
        (pid or "—", action, event),
    )


def extract(pdf):
    if not pdf or len(pdf) > LIMIT or not pdf.startswith(b"%PDF-"):
        return None
    try:
        doc = PdfReader(BytesIO(pdf))
        if doc.is_encrypted or not 1 <= len(doc.pages) <= 10:
            return None
        return " ".join(page.extract_text() or "" for page in doc.pages)
    except Exception:
        return None


def identifiers(text):
    return set(re.findall(r"\bP\d{2,6}\b", text.upper()))


def revoke(db, pid):
    db.execute(
        "UPDATE permits SET revoked=CURRENT_TIMESTAMP WHERE pid=? AND revoked IS NULL",
        (pid,),
    )


def activate(db, pid, rxid):
    revoke(db, pid)
    return db.execute(
        "INSERT INTO permits(pid,rxid) VALUES(?,?) RETURNING id", (pid, rxid)
    ).fetchone()[0]


def migrate(db, cfg):
    if db.execute("SELECT 1 FROM clinic_version").fetchone():
        return
    for phone, p in cfg["patients"].items():
        pid = p["id"]
        pdf = Path(p["path"]).read_bytes()
        digest = sha256(pdf).hexdigest()
        if digest != p["digest"].lower():
            raise ValueError("Empreinte de migration incorrecte")
        db.execute("INSERT INTO persons(pid,phone) VALUES(?,?)", (pid, phone))
        rid = db.execute(
            "INSERT INTO rx(pid,version,digest,pdf) VALUES(?,1,?,?) RETURNING id",
            (pid, digest, pdf),
        ).fetchone()[0]
        sent = db.execute(
            "SELECT event FROM dispatch WHERE patient=? AND digest=?", (pid, digest)
        ).fetchone()
        if p.get("authorized") is True or sent:
            aid = activate(db, pid, rid)
            if sent:
                db.execute(
                    """INSERT INTO deliveries(event,pid,rxid,permit,kind,line,recipient,created)
                    VALUES(?,?,?,?,'legacy',?,?,NULL)""",
                    (sent[0], pid, rid, aid, cfg["doctor"], phone),
                )
                if p.get("report"):
                    db.execute(
                        """INSERT INTO inbox(event,pid,sender,line,digest,decision,created)
                        VALUES(?,?,?,?,?,'Historique',NULL)""",
                        (sent[0], pid, phone, cfg["doctor"], p["report"].lower()),
                    )
            if p.get("authorized") is not True:
                revoke(db, pid)
    db.execute("INSERT INTO clinic_version VALUES(1)")


def claim(db, pid, line, phone, event, rid, aid, report, kind, reason=""):
    # Block older versions, changed destinations and pending/uncertain primary sends.
    row = db.execute(
        """SELECT r.pdf,r.digest FROM permits a JOIN persons p ON p.pid=a.pid
        JOIN rx r ON r.id=a.rxid AND r.pid=p.pid
        WHERE p.pid=? AND p.phone=? AND a.id=? AND a.revoked IS NULL AND r.id=?
        AND r.version=(SELECT max(version) FROM rx WHERE pid=p.pid)""",
        (pid, phone, aid, rid),
    ).fetchone()
    if not row or sha256(row[0]).hexdigest() != row[1]:
        raise ValueError("Autorisation ou fichier invalide")
    if kind != "auto":
        db.execute("INSERT INTO events VALUES(?,'sending',NULL)", (event,))
    else:
        db.execute("UPDATE events SET state='sending' WHERE id=?", (event,))
    db.execute(
        """INSERT INTO deliveries(event,pid,rxid,permit,report,kind,reason,line,recipient)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (event, pid, rid, aid, report, kind, reason, line, phone),
    )
    if report and kind != "resend":
        db.execute("UPDATE inbox SET decision='Traité' WHERE id=?", (report,))
    label = {
        "auto": "Transmission automatique",
        "manual": "Transmission validée",
        "resend": "Renvoi autorisé",
    }[kind]
    log(db, pid, label, event)
    return event, line, phone, row[0]


def apply_ai_decision(
    db, report_id: int, decision: str, pid: str | None, line: str, event: str
):
    """Execute an AI decision against the database.

    - approve: call claim() with kind='auto'
    - reject: mark inbox row as 'Rejeté'
    - hold: leave the row pending (no change)

    Returns the claim result (event, line, phone, pdf) for approve, or None otherwise.
    """
    if decision == REJECT:
        db.execute(
            "UPDATE inbox SET decision='Rejeté' WHERE id=? AND decision NOT IN ('Traité','Rejeté')",
            (report_id,),
        )
        log(db, pid, "Bilan rejeté par l'IA", event)
        return None

    if decision == HOLD:
        log(db, pid, "Bilan retenu par l'IA en attente de revue", event)
        return None

    if decision == APPROVE:
        # Approve requires an active permit and valid rx row
        row = db.execute(
            """SELECT p.phone, r.id, r.pdf, r.digest, a.id
               FROM persons p
               JOIN permits a ON a.pid = p.pid AND a.revoked IS NULL
               JOIN rx r ON r.id = a.rxid AND r.pid = p.pid
               WHERE p.pid = ? AND r.id = (
                   SELECT MAX(id) FROM rx WHERE pid = p.pid
               )""",
            (pid,),
        ).fetchone()
        if not row:
            log(db, pid, "IA approuvée mais aucun permis valide — rejeté", event)
            db.execute(
                "UPDATE inbox SET decision='Rejeté' WHERE id=? AND decision NOT IN ('Traité','Rejeté')",
                (report_id,),
            )
            return None
        phone, rid, pdf, digest, aid = row
        return claim(db, pid, line, phone, event, rid, aid, report_id, "auto")

    return None


def receive(db, cfg, line, sender, event, raw, text):
    """Apply under BEGIN IMMEDIATE. No external side effects.

    When AI_AUTONOMOUS=1, the AI provider may autonomously approve, reject, or
    hold a pending report — but only when its decision satisfies the doctor's
    prerequisites (all checks performed below). Otherwise the deterministic
    regex logic prevails and the override is logged.
    """
    if not db.execute(
        "INSERT INTO events VALUES(?,'ignored',NULL) ON CONFLICT DO NOTHING", (event,)
    ).rowcount:
        return
    row = db.execute("SELECT pid FROM persons WHERE phone=?", (sender,)).fetchone()
    pid = row[0] if row else None
    digest = sha256(raw).hexdigest() if raw else None
    ids = identifiers(text or "")
    permit = db.execute(
        "SELECT id,rxid FROM permits WHERE pid=? AND revoked IS NULL", (pid,)
    ).fetchone()

    # --- Deterministic decision (regex + DB checks) ---
    if not pid:
        det_decision = "Expéditeur inconnu"
    elif text is None:
        det_decision = "PDF invalide"
    elif (ids and ids != {pid}) or re.search(r"\bordonnance\b", text, re.I):
        det_decision = "Bilan non conforme"
    elif db.execute(
        """SELECT 1 FROM inbox WHERE pid=? AND digest=? AND decision
                       NOT IN ('Rejeté','PDF invalide','Bilan non conforme','Doublon bloqué')""",
        (pid, digest),
    ).fetchone():
        det_decision = "Doublon bloqué"
    elif ids != {pid} or not re.search(
        r"\b(?:bilan|analyses?|laboratoire)\b", text, re.I
    ):
        det_decision = "À vérifier"
    elif not permit:
        det_decision = "Non autorisé"
    elif db.execute("SELECT 1 FROM deliveries WHERE rxid=?", (permit[1],)).fetchone():
        det_decision = "Nouvelle autorisation requise"
    else:
        det_decision = "Validé"

    # --- Autonomous AI decision (opt-in, validated against prerequisites) ---
    decision = det_decision
    ai_note = ""
    if ai_autonomous() and text:
        stripped_text = strip_identifiers(text or "")
        context = (
            f"Patient [ID_PATIENT], décision déterministe: {det_decision}, "
            f"texte: {stripped_text[:500]}"
        )

        def _safe_approve(ai_decision: str, ctx: str) -> bool:
            """An AI 'approve' is safe only when every receive() prerequisite holds."""
            if ai_decision != APPROVE:
                return True  # reject and hold are always safe (conservative)
            if not pid or text is None:
                return False
            if ids and ids != {pid}:
                return False
            if re.search(r"\bordonnance\b", text, re.I):
                return False
            if db.execute(
                """SELECT 1 FROM inbox WHERE pid=? AND digest=? AND decision
                               NOT IN ('Rejeté','PDF invalide','Bilan non conforme','Doublon bloqué')""",
                (pid, digest),
            ).fetchone():
                return False
            if ids != {pid} or not re.search(
                r"\b(?:bilan|analyses?|laboratoire)\b", text, re.I
            ):
                return False
            if not permit:
                return False
            if db.execute(
                "SELECT 1 FROM deliveries WHERE rxid=?", (permit[1],)
            ).fetchone():
                return False
            return True

        ai_result = decide_for_report(context, validate=_safe_approve)
        if ai_result.decision != NONE and ai_result.safe:
            decision = ai_result.decision
            ai_note = (
                f" · IA: {ai_result.reason} ({ai_result.provider}/{ai_result.model})"
            )
        elif ai_result.decision != NONE and not ai_result.safe:
            ai_note = f" · IA override refusé: {ai_result.reason}"
    elif ai_enabled() and text:
        # Advisory-only mode (existing behavior)
        ai_suggestion = classify_with_ai(text)
        ai_note = f" · IA: {ai_suggestion}" if ai_suggestion else ""

    retain = decision in (
        "Validé",
        "Non autorisé",
        "À vérifier",
        "Nouvelle autorisation requise",
        APPROVE,
        REJECT,
        HOLD,
    )
    report = db.execute(
        """INSERT INTO inbox(event,pid,sender,line,digest,pdf,decision)
        VALUES(?,?,?,?,?,?,?) RETURNING id""",
        (
            event,
            pid,
            sender if pid else None,
            line,
            digest,
            raw if retain else None,
            decision,
        ),
    ).fetchone()[0]

    log(db, pid, decision + ai_note)

    # --- Execute the final decision ---
    if decision == "Validé":
        return claim(db, pid, line, sender, event, permit[1], permit[0], report, "auto")
    if decision == APPROVE:
        # AI approved — claim() re-verifies permit and rx inside a transaction
        return apply_ai_decision(db, report, APPROVE, pid, line, event)
    if decision == REJECT:
        db.execute(
            "UPDATE inbox SET decision='Rejeté' WHERE id=? AND decision NOT IN ('Traité','Rejeté')",
            (report,),
        )
        log(db, pid, "Bilan rejeté par l'IA", event)
        return None
    # HOLD or anything else: leave pending, no claim
    return None


def number(value):
    return value if type(value) is int and 0 <= value < 10**10 else None


def record_error(db, event, stage, http, error, category, state):
    # Only allow numeric provider codes. Raw responses may contain patient data.
    error = error if isinstance(error, dict) else {}
    code, subcode = number(error.get("code")), number(error.get("error_subcode"))
    db.execute(
        """INSERT INTO delivery_errors VALUES(?,?,?,?,?,?) ON CONFLICT(event) DO UPDATE SET
        stage=excluded.stage,http=excluded.http,code=excluded.code,subcode=excluded.subcode,category=excluded.category""",
        (event, stage, http, code, subcode, category),
    )
    db.execute("UPDATE events SET state=? WHERE id=?", (state, event))
    pid = db.execute("SELECT pid FROM deliveries WHERE event=?", (event,)).fetchone()[0]
    label = "Échec" if state == "failed" else "Envoi incertain"
    log(db, pid, f"{label} · {stage} · HTTP {http or '—'} · Meta {code or '—'}", event)


def deliver(db, job, gateway):
    if not job:
        return
    event, line, phone, pdf = job
    try:
        meta = gateway.send(line, phone, None, pdf)
        with db:
            if isinstance(meta, str):
                db.execute("UPDATE deliveries SET meta=? WHERE event=?", (meta, event))
            db.execute("UPDATE events SET state='accepted' WHERE id=?", (event,))
    except Exception as exc:
        stage = getattr(gateway, "delivery_stage", None)
        if stage not in ("upload", "send"):
            stage = "unknown"
        http, error = None, {}
        category = (
            "timeout"
            if isinstance(exc, (TimeoutError, httpx.TimeoutException))
            else "internal"
        )
        if isinstance(exc, httpx.HTTPStatusError):
            http = exc.response.status_code
            category = "http"
            try:
                error = exc.response.json().get("error")
            except (ValueError, AttributeError):
                pass
        rejected = http is not None and 400 <= http < 500 and http != 408
        state = "failed" if stage == "upload" or rejected else "uncertain"
        with db:
            record_error(db, event, stage, http, error, category, state)
        raise


def update_status(db, line, status):
    states = {"accepted": 0, "sent": 1, "failed": 2, "delivered": 3, "read": 4}
    new = status.get("status")
    if new not in states:
        return
    row = db.execute(
        """SELECT d.event,d.pid,e.state FROM deliveries d JOIN events e ON d.event=e.id
        WHERE d.meta=? AND d.line=? AND d.recipient=?""",
        (status.get("id"), line, status.get("recipient_id")),
    ).fetchone()
    if row and states[new] > states.get(row[2], -1):
        if new == "failed":
            errors = status.get("errors")
            err = errors[0] if isinstance(errors, list) and errors else {}
            record_error(db, row[0], "delivery", None, err, "callback", new)
            return
        db.execute("UPDATE events SET state=? WHERE id=?", (new, row[0]))
        log(db, row[1], "Statut Meta · " + new, row[0])
