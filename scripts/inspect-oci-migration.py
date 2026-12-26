"""Read-only migration preflight. Never print container environment values."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("command failed")
    return result.stdout.strip()


def main():
    root = Path(sys.argv[1])
    disk = shutil.disk_usage(root if root.exists() else Path.home())
    print(f"Migration preflight: free disk bytes={disk.free}")
    for name in ("cabinet-demo", "cabinet-doctor", "cabinet-public-demo"):
        try:
            container = json.loads(command("podman", "inspect", name))[0]
            source = command(
                "systemctl",
                "--user",
                "show",
                f"{name}.service",
                "--property=SourcePath",
                "--value",
            )
            directives = set()
            references = []
            if source and Path(source).is_file():
                for line in Path(source).read_text().splitlines():
                    line = line.strip()
                    if "=" not in line or line.startswith("#"):
                        continue
                    key, value = line.split("=", 1)
                    directives.add(key)
                    if key == "EnvironmentFile" and value:
                        path = value.replace("%h", str(Path.home()))
                        references.append(Path(os.path.expanduser(path)).is_file())
            print(
                f"{name}: quadlet_source={'present' if source and Path(source).is_file() else 'unavailable'}"
            )
            print(f"  directives={','.join(sorted(directives))}")
            print(
                f"  environment_file_references={len(references)} existing={sum(references)}"
            )
            keys = [
                item.split("=", 1)[0]
                for item in (container.get("Config", {}).get("Env") or [])
                if "=" in item
                and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item.split("=", 1)[0])
            ]
            print(f"  environment_keys={','.join(sorted(keys))}")
            command(
                "podman",
                "exec",
                name,
                "python",
                "-c",
                "import sqlite3; c=sqlite3.connect('file:/data/dispatch.db?mode=ro',uri=True); assert c.execute(\"SELECT name FROM sqlite_master WHERE name='events'\").fetchone(); c.close()",
            )
            print("  database_readonly=ok")
        except (RuntimeError, ValueError, OSError, KeyError, IndexError):
            print(f"{name}: preflight check incomplete; investigate before migration")


if __name__ == "__main__":
    main()
