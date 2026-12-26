"""Deterministic rankings and explicitly qualified static evidence."""

import re
from collections import Counter, deque
from collections.abc import Iterable

from .index import Inventory, Module, Symbol


def declarations(inventory: Inventory) -> Iterable[tuple[Module, Symbol]]:
    for module in inventory.modules:
        for symbol in module.symbols:
            yield module, symbol


def named(inventory: Inventory, name: str) -> list[tuple[Module, Symbol]]:
    matches = [
        (module, symbol)
        for module, symbol in declarations(inventory)
        if symbol.name == name or symbol.name.endswith(f".{name}")
    ]
    return [
        (module, symbol) for module, symbol in matches if symbol.name == name
    ] or matches


def dependencies(
    inventory: Inventory, roots: Iterable[Module], depth: int
) -> Iterable[tuple[Module, int]]:
    modules = {module.name: module for module in inventory.modules}
    names = set(modules)
    roots = list(roots)
    visited = {module.name for module in roots}
    queue = deque((module, 0) for module in roots)
    while queue:
        module, distance = queue.popleft()
        if distance >= depth:
            continue
        targets = {target for item in module.imports for target in item.targets(names)}
        for target in sorted(targets - visited):
            visited.add(target)
            dependency = modules[target]
            queue.append((dependency, distance + 1))
            yield dependency, distance + 1


def sites(module: Module, target: Module, symbol: Symbol) -> Iterable[tuple[int, str]]:
    """Report import syntax separately from unresolved identifier uses."""
    leaf = symbol.name.rsplit(".", 1)[-1]
    direct = symbol.name == f"{target.name}.{leaf}"
    exact = set()
    for item in module.imports:
        qualified = {f"{item.base}.{member}" for member in item.members}
        if symbol.kind == "module" and (
            symbol.name == item.base or symbol.name in qualified
        ):
            exact.add(item.line)
        elif direct and symbol.name in qualified:
            exact.add(item.line)
    yield from ((line, "static import") for line in sorted(exact))
    yield from (
        (line, "identifier heuristic")
        for identifier, line in module.uses
        if identifier == leaf and line not in exact
    )


def probable_tests(
    inventory: Inventory, targets: list[tuple[Module, Symbol]]
) -> Iterable[tuple[Module, int, str, Symbol | None]]:
    names = inventory.names
    ranked = []
    for test in inventory.modules:
        if not test.is_test or any(test.path == module.path for module, _ in targets):
            continue
        imported = {name for item in test.imports for name in item.targets(names)}
        for module, symbol in targets:
            evidence = list(sites(test, module, symbol))
            exact = [line for line, kind in evidence if kind == "static import"]
            uses = {line for line, kind in evidence if kind == "identifier heuristic"}
            body = next(
                (
                    declaration
                    for declaration in test.symbols
                    if declaration.name.rsplit(".", 1)[-1].startswith("test_")
                    and declaration.kind.endswith(("method", "function"))
                    and any(
                        declaration.start <= line <= declaration.end for line in uses
                    )
                ),
                None,
            )
            module_imports = [
                item.line for item in test.imports if module.name in item.targets(names)
            ]
            if exact:
                rank, line, reason = 0, exact[0], "symbol import"
            elif module.name in imported and evidence:
                rank, line, reason = 1, evidence[0][0], "module import and identifier"
            elif module_imports:
                rank, line, reason = 2, module_imports[0], "module import"
            elif evidence and symbol.kind != "module":
                rank, line, reason = 3, evidence[0][0], "identifier heuristic"
            else:
                continue
            ranked.append((rank, body is None, test.path, test, line, reason, body))
    seen = set()
    for _, _, path, test, line, reason, body in sorted(ranked, key=lambda row: row[:3]):
        if path not in seen:
            seen.add(path)
            yield test, line, reason, body


def terms(value: str) -> set[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return set(re.findall(r"[a-z0-9]{2,}", value.casefold()))


def ranked_context(
    inventory: Inventory, task: str
) -> list[tuple[Module, Symbol, tuple[str, ...], int]]:
    wanted = terms(task)
    wants_tests = bool(wanted & {"test", "tests", "testing", "assertion"})
    candidates = []
    frequency: Counter[str] = Counter()
    for module, symbol in declarations(inventory):
        leaf = terms(symbol.name.rsplit(".", 1)[-1]) & wanted
        other = terms(f"{symbol.name} {symbol.signature} {symbol.doc}") & wanted
        if other or leaf:
            candidates.append((module, symbol, leaf, other))
            frequency.update(leaf | other)
    ranked = [
        (
            module,
            symbol,
            tuple(sorted(other | leaf)),
            sum(
                1000 // frequency[word] * (3 if word in leaf else 1)
                for word in other | leaf
            )
            // (2 if module.is_test and not wants_tests else 1),
        )
        for module, symbol, leaf, other in candidates
    ]
    return sorted(
        ranked, key=lambda row: (-row[3], row[0].path, row[1].start, row[1].name)
    )
