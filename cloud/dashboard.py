"""Private Cloud Run service. Authentication is enforced by Cloud Run IAM."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from cabinet_app import cabinet, medical
from cabinet_app.ai.config import ai_autonomous
from cabinet_app.ai.decider import APPROVE, decide_for_report
from cabinet_app.cabinet import require
from cloud import pipeline, transport
from cloud.db import connect

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
UI = Path("cabinet_app/clinic_ui")


@app.middleware("http")
async def private(request, call_next):
    # Never run as the local dashboard. The browser uses the authenticated
    # Cloud Run proxy bound only to 127.0.0.1:8081.
    if os.getenv("K_SERVICE") != "cabinet-portal":
        return Response(status_code=403)
    if request.method == "POST" and (
        request.headers.get("origin") != "http://127.0.0.1:8081"
        or request.headers.get("content-type") != "application/json"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'",
        }
    )
    return response


@app.get("/")
def page():
    return Response(
        (UI / "index.html")
        .read_text(encoding="utf8")
        .replace('<html lang="fr">', '<html lang="fr" data-cloud="true">'),
        media_type="text/html",
    )


@app.get("/{asset}")
def asset(asset: str):
    require(asset in ("ui.js", "style.css"), "Fichier inconnu.")
    return FileResponse(UI / asset)


def execute(data):
    line = next(k for k, v in pipeline.routing().items() if v == "dispatch")
    cfg = {"doctor": line}
    action = data.get("action", "list")
    message = ""
    decisions = None
    with connect("dispatch") as db, db:
        if action not in ("download", "list"):
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended('cabinet',1))")
        if action == "download":
            return cabinet.document(db, data, False)
        if action in ("edit", "add"):
            cabinet.edit(db, False, data)
            if data.get("prescription"):
                transport.store(cabinet.decode(data["prescription"]))
            message = "Dossier enregistré."
        elif action == "reject":
            row = db.execute(
                """UPDATE inbox SET decision='Rejeté' WHERE id=? AND decision IN
                ('Non autorisé','À vérifier','Nouvelle autorisation requise','Expéditeur inconnu','Bilan non conforme')
                RETURNING pid""",
                (data["record"],),
            ).fetchone()
            require(row, "Bilan déjà traité.")
            medical.log(db, row[0], "Bilan classé sans envoi")
        elif action in ("allow", "revoke", "approve", "resend"):
            job = cabinet.manage(db, cfg, data)
            if job:
                event, line, phone, _ = job
                db.execute("UPDATE events SET state='queued' WHERE id=?", (event,))
                pipeline.queue(
                    db, event, line + ":" + phone, {"line": line, "manual": True}
                )
                message = "Décision enregistrée. En attente du traitement."
        elif action == "ai_decide":
            require(ai_autonomous(), "IA autonome désactivée.")
            snap = cabinet.snapshot(db, cfg, False)
            decisions = {}
            for report in snap.get("reports", []):
                if report.get("decision") in (
                    "Non autorisé",
                    "À vérifier",
                    "Nouvelle autorisation requise",
                ):
                    context = (
                        f"Patient [ID_PATIENT], décision déterministe: {report.get('decision')}, "
                        f"texte: rapport #{report.get('id')}"
                    )
                    ai_result = decide_for_report(
                        context,
                        validate=cast(
                            Callable[[str, str], bool],
                            lambda d, c, r=report: d != APPROVE or bool(r.get("pid")),
                        ),
                    )
                    decisions[str(report["id"])] = {
                        "decision": ai_result.decision,
                        "reason": ai_result.reason,
                        "safe": ai_result.safe,
                        "provider": ai_result.provider,
                    }
            message = f"IA autonome: {len(decisions)} dossier(s) évalué(s)."
        else:
            require(action == "list", "Action inconnue.")
        snap = cabinet.snapshot(db, cfg, False)
        result = dict(snap, message=message)
        result["ai_autonomous"] = ai_autonomous()
        if decisions:
            result["ai_decisions"] = decisions
        return result


@app.post("/api/live")
async def api(request: Request):
    length = request.headers.get("content-length", "")
    require(length.isdigit() and 0 < int(length) <= 5500000, "Taille incorrecte.")
    try:
        data = await request.json()
        require(isinstance(data, dict), "Requête incorrecte.")
        return await run_in_threadpool(execute, data)
    except (ValueError, KeyError, AttributeError, TypeError, psycopg.IntegrityError):
        raise HTTPException(
            400, "Données incorrectes ou demande déjà enregistrée."
        ) from None
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 -- never expose a patient record in an HTTP error
        raise HTTPException(503, "Service temporairement indisponible.") from None
