"""Run the cloud tests on an ephemeral, password-protected loopback cluster."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import psycopg


def check(bindir: Path, *, coverage: bool) -> None:
    bindir = bindir.resolve()
    command = [sys.executable, "-W", "error:::fastapi.testclient"]
    if coverage:
        command.extend(
            ["-m", "coverage", "run", "--data-file=.coverage.cloud", "--source=cloud"]
        )
    command.extend(["-m", "unittest", "-q", "cloud.integration"])
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        key = Path(tmp) / "password"
        password = secrets.token_hex(24)
        key.write_text(password + "\n")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        subprocess.run(
            [
                bindir / "initdb",
                "-D",
                data,
                "-U",
                "tester",
                "-A",
                "scram-sha-256",
                "--pwfile",
                key,
                "--no-locale",
                "-E",
                "UTF8",
            ],
            check=True,
        )
        ctl = [bindir / "pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [
                *ctl,
                "-l",
                Path(tmp) / "postgres.log",
                "-o",
                f"-h 127.0.0.1 -p {port}" + ("" if os.name == "nt" else f" -k {tmp}"),
                "start",
            ],
            check=True,
        )
        try:
            base = f"postgresql://tester:{password}@127.0.0.1:{port}/"
            env = dict(os.environ)
            for name in (
                "SQL_CONNECTION",
                "GROQ_API_KEY",
                "WHATSAPP_TOKEN",
                "OPENAI_API_KEY",
                "GOOGLE_APPLICATION_CREDENTIALS",
            ):
                env.pop(name, None)
            with psycopg.connect(base + "postgres", autocommit=True) as conn:
                for role in [
                    "work_dispatch",
                    "publish_dispatch",
                    "inbox_dispatch",
                    "admin_dispatch",
                ]:
                    conn.execute("CREATE ROLE " + role)
                for name in ("dispatch",):
                    conn.execute("CREATE DATABASE " + name)
                    env[name.upper() + "_DSN"] = base + name
            subprocess.run(
                command,
                env=env,
                check=True,
            )
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bindir", type=Path, help="PostgreSQL bin directory")
    parser.add_argument("--coverage", action="store_true", help="write .coverage.cloud")
    args = parser.parse_args()
    check(args.bindir, coverage=args.coverage)
