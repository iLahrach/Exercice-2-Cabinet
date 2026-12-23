import hmac
import json
import logging
import os
from contextlib import asynccontextmanager

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

log = logging.getLogger("uvicorn.error")


class Gateway:
    def graph(self, method, route, **kwargs):
        url = f"https://graph.facebook.com/{os.environ['GRAPH_VERSION']}/{route}"
        headers = {"Authorization": "Bearer " + os.environ["WHATSAPP_TOKEN"]}
        return (
            httpx.request(method, url, headers=headers, timeout=20, **kwargs)
            .raise_for_status()
            .json()
        )

    def download(self, media_id):
        meta = self.graph("GET", media_id)
        url = httpx.URL(meta["url"])
        if (
            url.scheme != "https"
            or url.port is not None
            or not (
                url.host.endswith(".facebook.com")
                or (
                    url.host == "lookaside.fbsbx.com"
                    and url.path.startswith("/whatsapp_business/attachments")
                )
            )
        ):
            log.warning("Media URL rejected")
            raise ValueError("Unexpected media host")
        log.info("Downloading WhatsApp media")
        headers = {"Authorization": "Bearer " + os.environ["WHATSAPP_TOKEN"]}
        with httpx.stream("GET", url, headers=headers, timeout=20) as stream:
            stream.raise_for_status()
            data = bytearray()
            for chunk in stream.iter_bytes():
                data.extend(chunk)
                if len(data) > 10_000_000:
                    raise ValueError("Media too large")
            return bytes(data)

    def send(self, line, sender, reply, pdf):
        payload = {"messaging_product": "whatsapp", "to": sender}
        if pdf:
            self.delivery_stage = "upload"
            media = self.graph(
                "POST",
                line + "/media",
                data={"messaging_product": "whatsapp"},
                files={"file": ("ordonnance.pdf", pdf, "application/pdf")},
            )
            payload.update(
                type="document",
                document={"id": media["id"], "filename": "ordonnance.pdf"},
            )
        else:
            payload.update(type="text", text={"body": reply})
        self.delivery_stage = "send"
        result = self.graph("POST", line + "/messages", json=payload)
        return result["messages"][0]["id"]


def verify(request: Request):
    q = request.query_params
    token = os.getenv("VERIFY_TOKEN")
    if (
        not token
        or q.get("hub.mode") != "subscribe"
        or not hmac.compare_digest(q.get("hub.verify_token", ""), token)
    ):
        raise HTTPException(403)
    return PlainTextResponse(q.get("hub.challenge", ""))


async def signed(request: Request, process):
    body = await request.body()
    secret = os.environ["META_APP_SECRET"]
    signature = "sha256=" + hmac.digest(secret.encode(), body, "sha256").hex()
    if not secret or not hmac.compare_digest(
        signature, request.headers.get("x-hub-signature-256", "")
    ):
        log.warning("Webhook signature rejected")
        raise HTTPException(403)
    try:
        await run_in_threadpool(process, json.loads(body))
        log.info("Webhook processing complete")
    except Exception as exc:
        status = (
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        )
        log.error("Webhook failure: %s status=%s", type(exc).__name__, status)
        raise HTTPException(503, "Processing failed") from None
    return {"ok": True}


def create_webhook(
    name, db, setup, configuration, handle, gateway, status_handler=None
):
    """One application per process, with a private config directory and SQLite file."""

    @asynccontextmanager
    async def lifespan(app):
        load_dotenv(db.parent / ".env", encoding="utf-8-sig")
        setup(db)
        yield

    application = FastAPI(
        title=name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    application.get("/webhook")(verify)

    def process(payload):
        cfg = configuration()
        for entry in payload.get("entry", []):
            for change in entry["changes"]:
                value = change["value"]
                line = value.get("metadata", {}).get("phone_number_id")
                if not line:
                    continue
                if status_handler and value.get("statuses"):
                    status_handler(db, cfg, line, value["statuses"])
                for msg in value.get("messages", []):
                    handle(db, cfg, line, msg, gateway())

    @application.post("/webhook")
    async def receive(request: Request):
        return await signed(request, process)

    return application
