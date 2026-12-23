import sqlite3
from contextlib import closing

from whatsapp import Gateway, create_webhook

from .medical import update_status
from .service import handle, registry, setup
from .settings import HOME, config


def statuses(path, cfg, line, receipts):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if registry(db, cfg)["doctor"] == line:
            for receipt in receipts:
                update_status(db, line, receipt)


def build(home=HOME, gateway=Gateway):
    return create_webhook(
        "Cabinet",
        home / "dispatch.db",
        setup,
        lambda: config(home),
        handle,
        gateway,
        statuses,
    )


app = build()
