"""Exercise discovery through its CLI in isolated synthetic Git worktrees."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.code_index.cache import scan, source_lines

TOOL_ROOT = Path(__file__).resolve().parents[2]


class CodeIndexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "--quiet", "--template=")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, check=True
        )

    def write(self, path, source):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source, encoding="utf-8")

    def cli(self, *args, cwd=None):
        env = {**os.environ, "PYTHONPATH": str(TOOL_ROOT), "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(
            [sys.executable, "-m", "tools.code_index", *args],
            cwd=cwd or self.root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_decorated_async_method_and_nested_function_ranges(self):
        self.write(
            "pkg/entry.py",
            """class Entry:
    @(
        register
    )
    async def call(self, value: int = 1, /, *, trace=False) -> int:
        def inner():
            return value
        return inner()
""",
        )
        self.git("add", "pkg/entry.py")
        result = self.cli(
            "symbol", "pkg.entry.Entry.call", "--source", cwd=self.root / "pkg"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "pkg/entry.py:2-8  async method pkg.entry.Entry.call", result.stdout
        )
        self.assertIn(
            "call(self, value: int=1, /, *, trace=False) -> int", result.stdout
        )
        self.assertIn("    2 |     @(\n", result.stdout)
        self.assertTrue(result.stdout.endswith("    8 |         return inner()\n"))
        nested = self.cli("symbol", "pkg.entry.Entry.call.<locals>.inner")
        self.assertIn("pkg/entry.py:6-7  function", nested.stdout)
        self.assertNotIn("return value", nested.stdout)

    def test_local_imports_and_probable_test_relationships(self):
        self.write("src/pkg/__init__.py", "")
        self.write("src/pkg/entry.py", "import decimal\nimport fastapi\n")
        self.write(
            "tests/test_entry.py",
            "from pkg import entry\nfrom unittest import TestCase\nclass Check(TestCase): pass\n",
        )
        self.git("add", "src", "tests")
        result = self.cli("build")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("External import roots (1)\nfastapi\n", result.stdout)
        self.assertIn("tests/test_entry.py -> pkg.entry", result.stdout)
        self.assertIn(
            "module pkg.entry", self.cli("outline", "src/pkg/entry.py").stdout
        )
        outline = self.cli("outline", r"src\pkg\entry.py")
        self.assertIn("[stdlib] import decimal", outline.stdout)
        self.assertIn("[external] import fastapi", outline.stdout)

    def test_excluded_tracked_and_untracked_content_is_unavailable(self):
        excluded = (
            ".private/local.py",
            "pkg/config.py",
            "data/snapshot.py",
            "pkg/generated/auto.py",
            "ignored.py",
        )
        self.write(".gitignore", "ignored.py\n")
        for path in (*excluded, "scratch.py", "valid.py", "binary.py"):
            self.write(
                path,
                "def excluded_marker(): pass\n"
                if path != "valid.py"
                else "def available(): pass\n",
            )
        (self.root / "binary.py").write_bytes(b"\0\xff\x01")
        self.git("add", "--force", *excluded, "binary.py", "valid.py")
        for path in (*excluded, "scratch.py", "binary.py", "../valid.py"):
            with self.subTest(path=path):
                result = self.cli("outline", path)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
        self.assertEqual(
            self.cli("symbol", "excluded_marker", "--source").returncode, 1
        )
        self.assertEqual(self.cli("symbol", "available").returncode, 0)

    def test_edits_invalid_source_and_deletion_refresh_locations(self):
        self.write("entry.py", "def before(): pass\n")
        self.git("add", "entry.py")
        self.assertIn("entry.py:1-1", self.cli("symbol", "before").stdout)
        self.write("entry.py", "\n\ndef after(): pass\n")
        self.assertEqual(self.cli("symbol", "before").returncode, 1)
        self.assertIn("entry.py:3-3", self.cli("symbol", "after").stdout)
        self.write("entry.py", "def after(\n")
        self.assertIn("entry.py (SyntaxError line 1)", self.cli("build").stdout)
        self.assertEqual(self.cli("symbol", "after").returncode, 1)
        (self.root / "entry.py").unlink()
        self.assertIn("entry.py (ValueError)", self.cli("build").stdout)
        self.assertEqual(self.cli("outline", "entry.py").returncode, 1)

    def test_cabinet_operational_exports_are_excluded_even_when_tracked(self):
        self.write(".gitignore", (TOOL_ROOT / ".gitignore").read_text(encoding="utf-8"))
        excluded = (
            "cabinet_app/patient_exports/export.py",
            "cabinet_app/clinical_documents/manifest.py",
            "cloud/whatsapp_payloads/replay.py",
            "infra/service_accounts/bootstrap.py",
        )
        for path in excluded:
            self.write(path, "def sensitive_marker(): pass\n")
        self.write("cabinet_app/eligible.py", "def available(): pass\n")
        self.git("add", "--force", *excluded, "cabinet_app/eligible.py")
        self.assertEqual(
            self.cli("symbol", "sensitive_marker", "--source").returncode, 1
        )
        self.assertEqual(self.cli("symbol", "available").returncode, 0)
        cache = (self.root / ".code-index.json").read_text(encoding="utf-8")
        for path in excluded:
            self.assertNotIn(path, cache)

    def test_result_line_and_character_limits(self):
        self.write("entry.py", "def find_one():\n    pass\ndef find_two():\n    pass\n")
        self.git("add", "entry.py")
        search = self.cli("search", "FIND", "--limit", "1")
        self.assertIn("... 1 more", search.stdout)
        self.assertNotIn("find_two", search.stdout)
        source = self.cli("symbol", "find_one", "--source", "--max-lines", "1")
        self.assertIn("1 source lines omitted", source.stdout)
        self.assertNotIn("pass", source.stdout)
        capped = self.cli("build", "--max-chars", "128")
        self.assertLessEqual(len(capped.stdout), 128)
        self.assertTrue(capped.stdout.endswith("... output truncated\n"))

    def test_exact_source_range_refreshes_and_respects_the_tracking_boundary(self):
        self.write("pkg/rule.py", "def run():\n    first = 1\n    return first\n")
        self.write("scratch.py", "private = 'synthetic'\n")
        self.git("add", "pkg/rule.py")
        self.cli("status")
        self.write("pkg/rule.py", "def run():\n    new = 2\n    return new\n")
        result = self.cli(
            "source", r"pkg\rule.py", "2", "3", "--json", cwd=self.root / "pkg"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertFalse(data["truncated"])
        self.assertEqual(
            [(row["line"], row["source"]) for row in data["rows"] if "source" in row],
            [(2, "    new = 2"), (3, "    return new")],
        )
        for path, start, end, code in (
            ("scratch.py", "1", "1", 1),
            ("../pkg/rule.py", "1", "1", 1),
            ("pkg/rule.py", "2", "1", 2),
            ("pkg/rule.py", "1", "101", 2),
            ("pkg/rule.py", "3", "4", 2),
        ):
            with self.subTest(path=path, start=start, end=end):
                result = self.cli("source", path, start, end)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_cache_reuses_unchanged_files_and_evicts_renamed_and_ignored_paths(self):
        self.write("one.py", "def first():\n    return 'body_only'\n")
        self.write("two.py", "def second(): pass\n")
        self.git("add", "one.py", "two.py")
        self.assertIn("2 parsed; 0 reused", self.cli("status").stdout)
        cache = self.root / ".code-index.json"
        self.assertNotIn("body_only", cache.read_text(encoding="utf-8"))
        self.assertIn("0 parsed; 2 reused", self.cli("status").stdout)
        self.git("mv", "one.py", "renamed.py")
        self.assertIn("1 parsed; 1 reused", self.cli("status").stdout)
        self.assertEqual(self.cli("symbol", "one.first").returncode, 1)
        self.assertIn("renamed.py:1-2", self.cli("symbol", "renamed.first").stdout)
        self.write(".gitignore", "two.py\n")
        self.assertEqual(self.cli("symbol", "second").returncode, 1)
        self.assertNotIn("two.py", cache.read_text(encoding="utf-8"))
        cache.write_text("{bad cache", encoding="utf-8")
        self.assertIn("1 parsed; 0 reused", self.cli("status").stdout)

        data = json.loads(cache.read_text(encoding="utf-8"))
        data["files"]["renamed.py"]["metadata"]["symbols"][1]["end"] = 999
        cache.write_text(json.dumps(data), encoding="utf-8")
        result = self.cli("symbol", "renamed.first", "--source")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("renamed.py:1-2", result.stdout)

    def test_reference_evidence_dependencies_and_tests(self):
        self.write(
            "pkg/rule.py",
            "from .base import step\ndef calculate():\n    return step()\n",
        )
        self.write("pkg/base.py", "import pkg.rule\ndef step(): pass\n")
        self.write(
            "tests/test_rule.py", "from pkg.rule import calculate as calc\ncalc()\n"
        )
        self.write("unrelated.py", "def run(obj): return obj.calculate()\n")
        self.git("add", "pkg", "tests", "unrelated.py")
        refs = json.loads(
            self.cli("references", "pkg.rule.calculate", "--json").stdout
        )["rows"][1:]
        self.assertEqual(
            [(row["path"], row["relevance"]) for row in refs],
            [
                ("tests/test_rule.py", "static import"),
                ("unrelated.py", "identifier heuristic"),
            ],
        )
        deps = self.cli("dependencies", "pkg.rule", "--depth", "4")
        self.assertIn("module pkg.base", deps.stdout)
        self.assertIn("Local import expansion (1)", deps.stdout)
        tests = self.cli("tests", "pkg.rule.calculate")
        self.assertIn("tests/test_rule.py:1  [probable: symbol import]", tests.stdout)

    def test_context_ranking_and_structured_truncation(self):
        self.write(
            "rule.py",
            'def check_status():\n    """Check the status.\n\n    Private detail."""\n    return 42\n',
        )
        self.write(
            "tests/test_rule.py",
            "import rule\ndef test_check_status(): rule.check_status()\n",
        )
        self.git("add", "rule.py", "tests")
        args = ("context", "check status", "--json", "--limit", "1")
        result = json.loads(self.cli(*args).stdout)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["rows"][1]["name"], "rule.check_status")
        self.assertEqual(result["rows"][1]["doc"], "Check the status.")
        self.assertNotIn("return 42", str(result))
        capped = self.cli(*args, "--max-chars", "128").stdout
        self.assertLessEqual(len(capped), 128)
        self.assertTrue(json.loads(capped)["truncated"])

    def test_overlapping_excerpts_and_mid_query_change(self):
        self.write(
            "rule.py",
            "def run():\n    def run():\n        return 42\n    return run()\n",
        )
        self.git("add", "rule.py")
        result = self.cli("symbol", "run", "--source", "--json")
        rows = json.loads(result.stdout)["rows"]
        self.assertEqual([row["line"] for row in rows if "source" in row], [1, 2, 3, 4])
        root, inventory = scan(self.root)
        self.write("rule.py", "def changed(): pass\n")
        with self.assertRaisesRegex(ValueError, "source changed"):
            source_lines(root, "rule.py", inventory.digests["rule.py"])
        with self.assertRaisesRegex(ValueError, "outside the worktree"):
            source_lines(root, "../rule.py", inventory.digests["rule.py"])

    def test_focused_context_combines_source_and_relationships(self):
        self.write(
            "rule.py",
            "import helper\ndef check_status():\n    return helper.status()\n",
        )
        self.write("helper.py", "def status(): return 1\n")
        self.write("tests/test_rule.py", "from rule import check_status\n")
        self.git("add", "rule.py", "helper.py", "tests")
        result = self.cli(
            "context", "rule.check_status", "--source", "--max-lines", "2", "--json"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertFalse(data["truncated"])
        rows = data["rows"]
        self.assertEqual(rows[1]["name"], "rule.check_status")
        self.assertEqual(rows[1]["relevance"], "qualified name")
        self.assertIn(
            "helper", [row.get("name") for row in rows if row.get("distance") == 1]
        )
        self.assertEqual([row["line"] for row in rows if "source" in row], [2, 3])
        lead = next(row for row in rows if row.get("path") == "tests/test_rule.py")
        self.assertEqual(lead["relevance"], "symbol import")
        self.assertLess(
            rows.index(lead), next(i for i, row in enumerate(rows) if "source" in row)
        )

    def test_test_lead_prefers_a_test_body_to_an_import_only_file(self):
        self.write("rule.py", "def check_status(): return True\n")
        self.write("tests/test_a.py", "from rule import check_status\n")
        self.write(
            "tests/test_b.py",
            "from rule import check_status\n\n"
            "def helper(): return check_status()\n\n"
            "def test_status():\n    assert check_status()\n",
        )
        self.git("add", "rule.py", "tests")
        result = self.cli("tests", "rule.check_status", "--limit", "1", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        lead = json.loads(result.stdout)["rows"][1]
        self.assertEqual(lead["path"], "tests/test_b.py")
        self.assertEqual(lead["line"], 1)
        self.assertEqual(lead["relevance"], "symbol import")
        self.assertEqual(lead["test"], "tests.test_b.test_status")
        self.assertEqual((lead["start"], lead["end"]), (5, 6))
