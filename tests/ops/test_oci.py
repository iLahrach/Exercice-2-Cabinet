"""Exercise deployment scripts with synthetic Podman and HTTP doubles on Linux."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OLD = "registry.example/cabinet@sha256:" + "a" * 64
NEW = "registry.example/cabinet@sha256:" + "b" * 64

PODMAN = """#!/usr/bin/env python3
import os, sys
from pathlib import Path
root = Path(os.environ["FAKE_ROOT"])
args = sys.argv[1:]
running = root / "running"
if args[:2] == ["image", "inspect"]:
    print(args[-1].split("@")[-1])
elif args[0] == "pull":
    pass
elif args[0] == "compose":
    if "ps" in args:
        print(args[-1])
    elif "up" in args:
        image = os.environ["CABINET_IMAGE"]
        if image == os.environ.get("FAIL_IMAGE") or (
            os.environ.get("FAIL_RESTORE") and image.endswith("a" * 64)
        ):
            sys.exit(1)
        running.write_text(image)
elif args[0] == "inspect":
    fmt = args[2]
    if fmt == "{{.Image}}":
        print(running.read_text().split("@")[-1])
    elif fmt == "{{.State.Running}}":
        print("true")
    elif fmt == "{{.RestartCount}}":
        print("0")
elif args[0] == "exec":
    pass
else:
    sys.exit(2)
"""
CURL = """#!/usr/bin/env python3
import os
from pathlib import Path
image = (Path(os.environ["FAKE_ROOT"]) / "running").read_text()
if os.environ.get("FAIL_HEALTH") and image.endswith("b" * 64):
    print("503", end="")
else:
    print("403" if "webhook" in __import__("sys").argv[-1] or
          "proxy" in __import__("sys").argv[-1] else "200", end="")
"""


@unittest.skipIf(os.name == "nt", "Run these POSIX deployment contracts on Linux")
class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "host"
        self.root.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for name, text in (
            ("podman", PODMAN),
            ("curl", CURL),
            ("sleep", "#!/bin/sh\nexit 0\n"),
        ):
            path = self.bin / name
            path.write_text(text)
            path.chmod(0o755)
        self.bundle = self.base / "bundle"
        self.bundle.mkdir()
        for name in (
            "deploy-oci.sh",
            "rollback-oci.sh",
            "oci-common.sh",
            "smoke-test.sh",
        ):
            shutil.copy(REPO / "scripts" / name, self.bundle)
        shutil.copy(REPO / "docker-compose.production.yml", self.bundle)
        (self.root / "compose.env").write_text("synthetic=true\n")
        (self.root / "checks.conf").write_text(
            "http://webhook/\nhttp://dashboard/\nhttp://proxy/\nhttp://peer/\n"
        )
        state = self.root / "state"
        snap = state / "snapshots" / "initial"
        snap.mkdir(parents=True)
        (snap / "image").write_text(OLD + "\n")
        (snap / "iid").write_text("0\n")
        (snap / "schema-state").write_text("compatible\n")
        shutil.copy(self.root / "compose.env", snap)
        shutil.copy(self.bundle / "docker-compose.production.yml", snap)
        (state / "current").write_text(str(snap) + "\n")
        (self.base / "running").write_text(OLD)
        self.env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "FAKE_ROOT": str(self.base),
            "OCI_SCHEMA_COMPATIBLE": "true",
            "OCI_MIN_FREE_KB": "0",
        }

    def run_script(self, script, *args, **env):
        return subprocess.run(
            ["sh", str(self.bundle / script), *map(str, args)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=30,
        )

    def deploy(self, iid=10, **env):
        return self.run_script("deploy-oci.sh", "deploy", self.root, iid, NEW, **env)

    def test_deploy_verify_and_manual_rollback(self):
        self.assertEqual(self.deploy().returncode, 0)
        self.assertEqual(self.deploy().returncode, 0)
        self.assertEqual(
            self.run_script("deploy-oci.sh", "verify", self.root, 10).returncode, 0
        )
        self.assertEqual(
            self.run_script("rollback-oci.sh", self.root, 10).returncode, 0
        )
        self.assertEqual((self.base / "running").read_text(), OLD)
        self.assertNotEqual(self.deploy(iid=9).returncode, 0)

    def test_startup_and_health_failures_restore_previous(self):
        for env in ({"FAIL_IMAGE": NEW}, {"FAIL_HEALTH": "true"}):
            with self.subTest(env=env):
                self.assertNotEqual(self.deploy(**env).returncode, 0)
                self.assertEqual((self.base / "running").read_text(), OLD)

    def test_rollback_failure_is_reported(self):
        result = self.deploy(FAIL_HEALTH="true", FAIL_RESTORE="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Rollback failed", result.stdout)

    def test_schema_approval_and_invalid_image_are_rejected(self):
        self.assertNotEqual(self.deploy(OCI_SCHEMA_COMPATIBLE="false").returncode, 0)
        self.assertNotEqual(
            self.run_script(
                "deploy-oci.sh", "deploy", self.root, 10, "latest"
            ).returncode,
            0,
        )
        self.assertEqual((self.base / "running").read_text(), OLD)

    def test_ssh_failure_stops_before_upload(self):
        for name in ("ssh", "scp"):
            path = self.bin / name
            path.write_text(
                "#!/bin/sh\n"
                + ("exit 1\n" if name == "ssh" else 'touch "$FAKE_ROOT/uploaded"\n')
            )
            path.chmod(0o755)
        (self.base / "release.txt").write_text("image=" + NEW + "\n")
        result = subprocess.run(
            ["sh", str(REPO / "scripts/ci-oci.sh"), "deploy"],
            cwd=self.base,
            env={
                **self.env,
                "OCI_HOST": "example.invalid",
                "OCI_SSH_USER": "deploy",
                "OCI_DEPLOY_PATH": "/srv/cabinet",
                "GITHUB_SHA": "a" * 40,
                "OCI_DEPLOY_RUN": "10",
                "OCI_DEPLOY_ENABLED": "true",
                "OCI_SCHEMA_COMPATIBLE": "true",
                "OCI_SSH_KEY_FILE": "/synthetic/key",
                "OCI_KNOWN_HOSTS_FILE": "/synthetic/hosts",
            },
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.base / "uploaded").exists())

    def test_container_failure_produces_failed_report(self):
        docker = self.bin / "docker"
        docker.write_text("#!/bin/sh\nexit 1\n")
        docker.chmod(0o755)
        (self.base / "scripts").mkdir()
        shutil.copy(REPO / "scripts/smoke.py", self.base / "scripts")
        result = subprocess.run(
            ["sh", str(REPO / "scripts/regress-container.sh")],
            cwd=self.base,
            env={**self.env, "CANDIDATE_IMAGE": NEW},
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('failures="1"', (self.base / "container-results.xml").read_text())
