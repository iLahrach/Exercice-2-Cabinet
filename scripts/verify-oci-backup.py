"""Verify a host-local SQLite backup and restore without touching live data."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def copy_database(source: Path, destination: Path) -> None:
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(destination)) as copy,
    ):
        original.backup(copy, pages=256, sleep=0.1)
        if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("SQLite integrity check failed")
        if (
            copy.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone()
            is None
        ):
            raise RuntimeError("Expected SQLite schema missing")


def main() -> None:
    os.umask(0o077)
    backup_root = Path(sys.argv[1]) / "migration-backups"
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup_root.is_symlink() or backup_root.stat().st_mode & 0o077:
        raise RuntimeError("Backup directory must be private")
    generation = Path(tempfile.mkdtemp(prefix="verified-", dir=backup_root))
    try:
        for volume in ("cabinet-data", "cabinet-public-data"):
            mount = subprocess.check_output(
                ["podman", "volume", "inspect", "--format", "{{.Mountpoint}}", volume],
                text=True,
            ).strip()
            backup = generation / f"{volume}.sqlite3"
            with tempfile.TemporaryDirectory(dir=generation) as scratch:
                copy_database(Path(mount) / "dispatch.db", backup)
                copy_database(backup, Path(scratch) / "restored.sqlite3")
    except BaseException:
        shutil.rmtree(generation)
        raise
    print(
        "Host-local SQLite backup and scratch restore verified for both Cabinet volumes"
    )


if __name__ == "__main__":
    main()
