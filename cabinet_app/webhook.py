import logging
import sqlite3
from contextlib import asynccontextmanager, closing

from dotenv import load_dotenv
from fastapi import FastAPI, Request

from whatsapp import Gateway, signed, verify

from . import inbound, pairing
from .medical import update_status
from .service import handle, registry, setup
from .settings import DATA, HOME, config


def statuses(path, cfg, line, receipts):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if registry(db, cfg)["doctor"] == line:
            for receipt in receipts:
                update_status(db, line, receipt)


def build(home=HOME, gateway=Gateway):
    db = (DATA if home == HOME else home) / "dispatch.db"

    @asynccontextmanager
    async def lifespan(app):
        load_dotenv(home / ".env", encoding="utf-8-sig")
        setup(db)
        with closing(sqlite3.connect(db)) as conn, conn:
            pairing.schema(conn)
        yield

    app = FastAPI(
        title="Cabinet",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.get("/webhook")(verify)

    def process(payload):
        cfg = config(home)
        for line, value in inbound.values(payload):
            with closing(sqlite3.connect(db)) as conn:
                if registry(conn, cfg).get("doctor") != line:
                    logging.getLogger("uvicorn.error").warning(
                        "Cabinet ignored: line mismatch"
                    )
                    continue
            receipts = list(inbound.receipts(value))
            if receipts:
                statuses(db, cfg, line, receipts)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if registry(conn, cfg).get("doctor") != line:
                    continue
                verified = pairing.messages(conn, line, value)
            for msg in inbound.documents(verified):
                handle(db, cfg, line, msg, gateway())

    @app.post("/webhook")
    async def receive(request: Request):
        return await signed(request, process)

    return app


app = build()
