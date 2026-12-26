"""PostgreSQL transactions and idempotent schema bootstrap. No implicit SQLite fallback."""

import os
from contextlib import contextmanager
from pathlib import Path
from typing import TypedDict

import psycopg

DOMAINS = ("dispatch",)


class ConnectionOptions(TypedDict, total=False):
    host: str
    dbname: str


class Database:
    """Reuse the domain queries with psycopg parameter binding."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, args=()):
        return self.conn.execute(sql.replace("?", "%s"), args)

    def __enter__(self):
        self.tx = self.conn.transaction()
        self.tx.__enter__()
        return self

    def __exit__(self, *exc):
        return self.tx.__exit__(*exc)


@contextmanager
def connect(domain):
    if domain not in DOMAINS:
        raise ValueError("Unknown domain")
    options: ConnectionOptions = {}
    if os.environ.get("SQL_CONNECTION"):
        options = {
            "host": "/cloudsql/" + os.environ["SQL_CONNECTION"],
            "dbname": domain,
        }
    with psycopg.connect(
        os.environ[domain.upper() + "_DSN"],
        autocommit=True,
        connect_timeout=8,
        **options,
    ) as conn:
        conn.execute("SET TIME ZONE 'UTC'")
        conn.execute("SET lock_timeout = '60s'")
        yield Database(conn)


def migrate(domain):
    with connect(domain) as db, db:
        db.execute("SELECT pg_advisory_xact_lock(76001)")
        for name in ("common", domain):
            db.conn.execute(
                Path(__file__).with_name(name + ".sql").read_text(encoding="utf8")
            )


if __name__ == "__main__":
    import sys

    migrate(sys.argv[1])
