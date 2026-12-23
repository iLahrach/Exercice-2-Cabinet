"""Separate ASGI entry points for Cloud Run. No local .env or database."""

import hmac
import json
import os
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from cloud import pipeline
from cloud.db import DOMAINS
from whatsapp import verify


def service():
    return FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


webhook = service()
publisher = service()
worker = service()
webhook.get("/webhook")(verify)


@webhook.post("/webhook")
async def receive(request: Request):
    raw = await request.body()
    secret = os.environ["META_APP_SECRET"]
    expected = "sha256=" + hmac.digest(secret.encode(), raw, "sha256").hex()
    if not secret or not hmac.compare_digest(
        expected, request.headers.get("x-hub-signature-256", "")
    ):
        raise HTTPException(403)
    try:
        await run_in_threadpool(pipeline.ingest, json.loads(raw))
    except Exception:  # noqa: BLE001 -- never expose signed bodies or provider errors
        raise HTTPException(503, "Receipt failed") from None
    return {"ok": True}


@publisher.post("/publish")
def publish():
    failed = False
    for domain in DOMAINS:
        try:
            stalled = pipeline.publish(domain)
            if stalled:
                print(
                    json.dumps(
                        {
                            "severity": "ERROR",
                            "event": "outbox_stalled",
                            "domain": domain,
                            "count": stalled,
                        }
                    ),
                    flush=True,
                )
        except Exception:  # noqa: BLE001 -- never expose signed bodies or provider errors
            failed = True
    if failed:
        raise HTTPException(503, "Publication failed")
    return {"ok": True}


@worker.post("/work")
def work(token: dict):
    try:
        pipeline.work(os.environ["DOMAIN"], UUID(token["token"]))
    except Exception:  # noqa: BLE001 -- never expose signed bodies or provider errors
        print(
            json.dumps(
                {
                    "event": "task_error",
                    "severity": "ERROR",
                    "domain": os.getenv("DOMAIN"),
                }
            ),
            flush=True,
        )
        raise HTTPException(503, "Task failed") from None
    return {"ok": True}
