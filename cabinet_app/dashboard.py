"""Loopback-only clinic demo. Never mount on the public webhook."""

import json
import os
import re
import secrets
import sqlite3
import sys
from collections.abc import Callable
from contextlib import asynccontextmanager, closing
from threading import RLock
from typing import TYPE_CHECKING, cast

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from . import cabinet, medical
from .ai.advisor import build_summary
from .ai.config import ai_autonomous, ai_enabled
from .ai.decider import APPROVE, decide_for_report
from .cabinet import require
from .service import registry, setup
from .settings import DATA, HOME, config

if TYPE_CHECKING:
    from whatsapp import Gateway as MetaGateway

ROOT = DATA / ".private"
LIVE = DATA / "dispatch.db"
SIM = ROOT / "simulation.db"
LOCK = RLock()
UI_PORT = int(os.getenv("CABINET_UI_PORT", "8791"))
ALLOWED_HOSTS = tuple(f"{host}:{UI_PORT}" for host in ("127.0.0.1", "localhost"))
CODE = ROOT / "acces.txt"
ASSETS = HOME / "clinic_ui"


def initial(sim):
    return config(sim=sim)


def save(db, cfg):
    db.execute("INSERT OR REPLACE INTO clinic_settings VALUES(1,?)", (json.dumps(cfg),))


DOCTOR_ACTIONS = frozenset(
    ("allow", "revoke", "approve", "resend", "line", "ai_decide")
)


def live_access(runtime, request):
    values = request.headers.getlist("x-cabinet-google-access")
    try:
        credentials = json.loads((runtime.ROOT / "google-access.json").read_bytes())
    except FileNotFoundError:
        if values:
            return "google", None
        code = request.headers.get("x-clinic-code", "").encode()
        return "code", "doctor" if secrets.compare_digest(
            code, runtime.CODE.read_bytes()
        ) else None
    except (OSError, ValueError):
        return "google", None

    if (
        not isinstance(credentials, dict)
        or set(credentials) != {"doctor", "assistant"}
        or any(
            not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
            for value in credentials.values()
        )
        or credentials["doctor"] == credentials["assistant"]
        or len(values) != 1
    ):
        return "google", None
    for role, token in credentials.items():
        if secrets.compare_digest(values[0].encode(), token.encode()):
            return "google", role
    return "google", None


def build(runtime):
    def prepare():
        runtime.ROOT.mkdir(exist_ok=True, mode=0o700)
        if not runtime.CODE.exists():
            with runtime.CODE.open("x") as out:
                out.write(secrets.token_hex(10))
        setup(runtime.SIM)
        with closing(sqlite3.connect(runtime.SIM)) as db, db:
            if not db.execute("SELECT 1 FROM clinic_settings").fetchone():
                save(db, runtime.initial(True))

        for sim, path in ((True, runtime.SIM), (False, runtime.LIVE)):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                medical.migrate(db, registry(db, runtime.initial(sim)))

    def execute(sim, data):
        path = runtime.SIM if sim else runtime.LIVE
        action = data.get("action", "list")
        options = None
        if action in ("lines", "line"):
            require(not sim, "Mode WhatsApp requis.")
            options = cabinet.lines()
        with LOCK, closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            message = ""
            job = None
            with db:
                if action not in ("list", "simulate", "lines", "download"):
                    db.execute("BEGIN IMMEDIATE")
                cfg = registry(db, runtime.initial(sim))
                if action == "simulate":
                    require(sim, "Simulation uniquement.")
                    message = cabinet.simulate(path, db, cfg, data)
                elif action == "reset":
                    require(sim, "Simulation uniquement.")
                    for table in (
                        "deliveries",
                        "inbox",
                        "dispatch",
                        "events",
                        "clinic_log",
                    ):
                        db.execute("DELETE FROM " + table)
                    medical.log(db, None, "Nouvelle session")
                    message = "Essais effacés. Patients et versions conservés."
                elif action == "download":
                    return cabinet.document(db, data, sim)
                elif action == "line":
                    line = data["line"]
                    require(
                        options is not None
                        and line != cfg.get("shop")
                        and any(o["id"] == line for o in options),
                        "Ligne Meta non disponible.",
                    )
                    cfg["doctor"] = line
                    save(db, cfg)
                    medical.log(db, None, "Ligne configurée")
                    message = "Ligne enregistrée."
                elif action in ("add", "edit"):
                    cabinet.edit(db, sim, data)
                    message = "Dossier enregistré. Toute nouvelle ordonnance doit être autorisée."
                elif action == "reject":
                    row = db.execute(
                        "SELECT pid,decision FROM inbox WHERE id=?", (data["record"],)
                    ).fetchone()
                    require(
                        row
                        and row[1]
                        in (
                            "Non autorisé",
                            "À vérifier",
                            "Nouvelle autorisation requise",
                            "Expéditeur inconnu",
                            "Bilan non conforme",
                        ),
                        "Dossier déjà traité.",
                    )
                    db.execute(
                        "UPDATE inbox SET decision='Rejeté' WHERE id=?",
                        (data["record"],),
                    )
                    medical.log(db, row[0], "Bilan classé sans envoi")
                elif action == "ai_decide":
                    require(sim, "Simulation uniquement.")
                    require(ai_autonomous(), "IA autonome désactivée.")
                    snap = cabinet.snapshot(db, cfg, sim)
                    decisions = {}
                    for report in snap.get("reports", []):
                        if report.get("decision") in (
                            "Non autorisé",
                            "À vérifier",
                            "Nouvelle autorisation requise",
                        ):
                            context = (
                                f"Patient [ID_PATIENT], "
                                f"décision déterministe: {report.get('decision')}, "
                                f"texte: rapport #{report.get('id')}"
                            )
                            ai_result = decide_for_report(
                                context,
                                validate=cast(
                                    Callable[[str, str], bool],
                                    lambda d, c, r=report: (
                                        d != APPROVE or bool(r.get("pid"))
                                    ),
                                ),
                            )
                            decisions[str(report["id"])] = {
                                "decision": ai_result.decision,
                                "reason": ai_result.reason,
                                "safe": ai_result.safe,
                                "provider": ai_result.provider,
                            }
                    message = f"IA autonome: {len(decisions)} dossier(s) évalué(s)."
                elif action in ("allow", "revoke", "approve", "resend"):
                    job = cabinet.manage(db, cfg, data)
                else:
                    require(action in ("list", "lines"), "Action inconnue.")
            if job:
                gateway: cabinet.LocalOutbox | MetaGateway
                if sim:
                    gateway = cabinet.LocalOutbox()
                else:
                    from whatsapp import Gateway

                    gateway = Gateway()
                try:
                    medical.deliver(db, job, gateway)
                    message = (
                        "Remise locale enregistrée."
                        if sim
                        else "Demande acceptée par Meta."
                    )
                except Exception:
                    result = db.execute(
                        "SELECT state FROM events WHERE id=?", (job[0],)
                    ).fetchone()
                    message = (
                        "Échec de transmission. Consultez les détails dans les envois."
                        if result and result[0] == "failed"
                        else "Envoi incertain. Vérifiez auprès du patient avant tout nouvel essai."
                    )
            snapshot = cabinet.snapshot(db, cfg, sim)
            ai_advice = None
            if ai_enabled():
                advice = {}
                for report in snapshot.get("reports", []):
                    if report.get("decision") in (
                        "Non autorisé",
                        "À vérifier",
                        "Nouvelle autorisation requise",
                    ):
                        context = (
                            f"Patient {report.get('pid')}, "
                            f"décision: {report.get('decision')}"
                        )
                        summary = build_summary(context)
                        if summary:
                            advice[report["id"]] = summary
                if advice:
                    ai_advice = advice
            db.execute("BEGIN")
            result = dict(snapshot, message=message, lines=options)
            result["ai_autonomous"] = ai_autonomous()
            if ai_advice:
                result["ai_advice"] = ai_advice
            if "decisions" in locals() and decisions:
                result["ai_decisions"] = decisions
            return result

    @asynccontextmanager
    async def startup(app):
        load_dotenv(runtime.HOME / ".env", encoding="utf-8-sig")
        setup(runtime.LIVE)
        prepare()
        yield

    app = FastAPI(lifespan=startup, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local(request, call_next):
        if request.headers.get("host") not in runtime.ALLOWED_HOSTS:
            return Response(status_code=403)
        if (
            request.method == "POST"
            and request.headers.get("origin") != "http://" + request.headers["host"]
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            }
        )
        return response

    @app.get("/api/session")
    def session(request: Request):
        method, role = live_access(runtime, request)
        return {"method": method, "role": role}

    @app.post("/api/{mode}")
    async def api(mode: str, request: Request):
        require(mode in ("simulation", "live"), "Mode inconnu.")
        require(
            request.headers.get("content-type") == "application/json", "JSON attendu."
        )
        role = "doctor"
        if mode == "live":
            method, role = live_access(runtime, request)
            if role is None:
                detail = (
                    "Connexion Google requise."
                    if method == "google"
                    else "Code du cabinet incorrect."
                )
                raise HTTPException(401, detail)
        length = request.headers.get("content-length", "")
        require(
            length.isdigit() and int(length) <= 5_500_000, "Fichiers trop volumineux."
        )
        try:
            data = await request.json()
            require(isinstance(data, dict), "Requête incorrecte.")
            if role == "assistant" and data.get("action") in DOCTOR_ACTIONS:
                raise HTTPException(403, "Action réservée au médecin.")
            result = await run_in_threadpool(execute, mode == "simulation", data)
            if isinstance(result, dict):
                result["role"] = role
            return result
        except sqlite3.IntegrityError:
            raise HTTPException(
                409, "Numéro, document ou envoi déjà enregistré."
            ) from None
        except (AttributeError, TypeError, KeyError, ValueError, OSError):
            raise HTTPException(
                400, "Données invalides ou fichier inaccessible."
            ) from None

    @app.get("/")
    def home():
        return FileResponse(ASSETS / "index.html")

    @app.get("/{asset}")
    def asset(asset: str):
        require(asset in ("style.css", "ui.js"), "Fichier inconnu.")
        return FileResponse(ASSETS / asset)

    return app


app = build(sys.modules[__name__])

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8791, access_log=False)
