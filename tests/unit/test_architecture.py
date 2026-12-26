"""Enforce static import direction for both Cabinet deployments."""

import unittest
from pathlib import Path, PurePosixPath

from tools.code_index.index import Module, parse

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ("cabinet_app.domain", "cloud.domain", "cabinet_app.inbound")
APPLICATION = (
    "cabinet_app.application",
    "cloud.application",
    "cabinet_app.service",
    "cloud.pipeline",
)
INFRASTRUCTURE = (
    "cabinet_app.infrastructure",
    "cloud.infrastructure",
    "cabinet_app.cabinet",
    "cabinet_app.settings",
    "cloud.db",
    "cloud.transport",
    "whatsapp",
    "google",
    "httpx",
    "httpx2",
    "psycopg",
    "pypdf",
    "requests",
    "sqlite3",
)
DELIVERY = (
    "cabinet_app.delivery",
    "cloud.delivery",
    "cabinet_app.dashboard",
    "cabinet_app.webhook",
    "cloud.api",
    "cloud.dashboard",
    "fastapi",
    "starlette",
    "uvicorn",
)
# Exact legacy edges. Remove each entry when its dependency is inverted.
APPLICATION_EXCEPTIONS = {
    ("cabinet_app.service", "sqlite3"),
    ("cloud.pipeline", "cloud.db.connect"),
    ("cloud.pipeline", "cloud.transport"),
    ("cloud.pipeline", "whatsapp.Gateway"),
}
# Pairing's CLI imports registry locally while the service calls pairing.
CYCLE_EXCEPTIONS = {
    ("cabinet_app.pairing", "cabinet_app.service"),
    ("cabinet_app.service", "cabinet_app.pairing"),
}


def within(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)


def is_test(module: Module) -> bool:
    path = PurePosixPath(module.path)
    return (
        "tests" in path.parts
        or path.stem.startswith("test_")
        or path.stem.endswith("_test")
        or module.name == "cloud.integration"
    )


def boundary_violations(
    modules: list[Module], app_exceptions: set[tuple[str, str]]
) -> list[str]:
    violations = []
    used_exceptions = set()
    test_modules = tuple(module.name for module in modules if is_test(module))
    for module in modules:
        if is_test(module):
            continue
        forbidden = (
            "tests",
            "cabinet_app.tests",
            "cloud.tests",
            "tools",
            "scripts",
            *test_modules,
        )
        if not within(module.name, ("cloud",)):
            forbidden += ("cloud",)
        if within(module.name, DOMAIN):
            forbidden += INFRASTRUCTURE + DELIVERY
        if within(module.name, APPLICATION):
            forbidden += INFRASTRUCTURE
        for item in module.imports:
            targets = [f"{item.base}.{name}" for name in item.members] or [item.base]
            for target in sorted(targets):
                if not within(target, forbidden):
                    continue
                edge = (module.name, target)
                if edge in app_exceptions:
                    used_exceptions.add(edge)
                else:
                    violations.append(
                        f"{module.path}:{item.line} forbidden import {target}"
                    )
    violations.extend(
        f"Remove stale import exception {edge}"
        for edge in sorted(app_exceptions - used_exceptions)
    )
    return violations


def cycle_violations(
    modules: list[Module], exceptions: set[tuple[str, str]]
) -> list[str]:
    names = {module.name for module in modules if not is_test(module)}
    edges = {
        module.name: {
            target for item in module.imports for target in item.targets(names)
        }
        for module in modules
        if module.name in names
    }
    cyclic = set()
    for source, targets in edges.items():
        for target in targets:
            pending = [target]
            seen = set()
            while pending:
                node = pending.pop()
                if node == source:
                    cyclic.add((source, target))
                    break
                if node not in seen:
                    seen.add(node)
                    pending.extend(edges[node] - seen)
    return [
        *(
            f"Import cycle through {source} -> {target}"
            for source, target in sorted(cyclic - exceptions)
        ),
        *(
            f"Remove stale cycle exception {edge}"
            for edge in sorted(exceptions - cyclic)
        ),
    ]


class ArchitectureTests(unittest.TestCase):
    def test_runtime_imports(self):
        paths = [ROOT / "whatsapp.py"]
        for package in ("cabinet_app", "cloud"):
            self.assertTrue((ROOT / package / "__init__.py").is_file())
            paths.extend((ROOT / package).rglob("*.py"))
        modules = [
            parse(
                PurePosixPath(path.relative_to(ROOT).as_posix()),
                path.read_text(encoding="utf-8"),
            )
            for path in sorted(paths)
        ]
        violations = boundary_violations(modules, APPLICATION_EXCEPTIONS)
        violations.extend(cycle_violations(modules, CYCLE_EXCEPTIONS))
        self.assertFalse(violations, "\n" + "\n".join(violations))

    def test_layer_and_test_imports_are_rejected(self):
        modules = [
            parse(
                PurePosixPath("cloud/domain/rules.py"),
                "from cloud import db\nfrom fastapi import Request\n",
            ),
            parse(
                PurePosixPath("cloud/application/work.py"),
                "from cloud import transport\n",
            ),
            parse(PurePosixPath("cloud/api.py"), "from cloud import test_adapter\n"),
            parse(PurePosixPath("cloud/test_adapter.py"), ""),
        ]
        self.assertEqual(
            [line.rsplit(" ", 1)[-1] for line in boundary_violations(modules, set())],
            ["cloud.db", "fastapi.Request", "cloud.transport", "cloud.test_adapter"],
        )

    def test_new_cycle_through_a_legacy_edge_is_rejected(self):
        modules = [
            parse(PurePosixPath("cloud/a.py"), "from . import b\n"),
            parse(PurePosixPath("cloud/b.py"), "from . import a, c\n"),
            parse(PurePosixPath("cloud/c.py"), "def late():\n    from . import a\n"),
        ]
        self.assertEqual(
            cycle_violations(modules, {("cloud.a", "cloud.b"), ("cloud.b", "cloud.a")}),
            [
                "Import cycle through cloud.b -> cloud.c",
                "Import cycle through cloud.c -> cloud.a",
            ],
        )
