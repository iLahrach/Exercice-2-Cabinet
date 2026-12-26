"""Command-line entry point for the on-demand source index."""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from io import TextIOWrapper
from pathlib import Path, PurePosixPath

from .cache import scan, source_lines
from .index import Inventory, Module, Symbol
from .query import (
    declarations,
    dependencies,
    named,
    probable_tests,
    ranked_context,
    sites,
)


class Row(str):
    """A display row with machine-readable fields."""

    fields: dict

    def __new__(cls, display: str, **fields):
        row = super().__new__(cls, display)
        row.fields = fields
        return row


def bounded(maximum: int, minimum: int = 1):
    def convert(value: str) -> int:
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"use a value from {minimum} to {maximum}")
        return number

    return convert


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        description="Discover tracked Python source without importing it."
    )
    commands = cli.add_subparsers(dest="command", required=True)
    build = commands.add_parser(
        "build", help="show a fresh inventory, dependencies and metrics"
    )
    search = commands.add_parser(
        "search", help="find metadata by case-insensitive substring"
    )
    search.add_argument("keyword")
    symbol = commands.add_parser(
        "symbol", help="find an exact qualified name or dotted suffix"
    )
    symbol.add_argument("name")
    outline = commands.add_parser(
        "outline", help="show symbols and imports for a repo-relative Python path"
    )
    outline.add_argument("path")
    source = commands.add_parser(
        "source", help="read an exact range from eligible Python source"
    )
    source.add_argument("path")
    source.add_argument("start", type=bounded(sys.maxsize))
    source.add_argument("end", type=bounded(sys.maxsize))
    status = commands.add_parser(
        "status", help="refresh and show cache and inventory counts"
    )
    deps = commands.add_parser(
        "dependencies", help="show imports and bounded local expansion"
    )
    refs = commands.add_parser(
        "references", help="show explicit import sites and identifier leads"
    )
    tests = commands.add_parser("tests", help="show probable associated test files")
    context = commands.add_parser(
        "context",
        help="resolve a qualified name or rank declarations, dependencies and tests",
    )
    for command in (symbol, context):
        command.add_argument(
            "--source",
            action="store_true",
            help="include bounded excerpts after metadata",
        )
        command.add_argument(
            "--max-lines",
            type=bounded(100),
            default=30,
            help="maximum source lines per match",
        )
    for command in (deps, refs, tests, context):
        command.add_argument("name")
    for command in (deps, context):
        command.add_argument("--depth", type=bounded(4, 0), default=1)
    for command in (
        build,
        status,
        search,
        symbol,
        outline,
        source,
        deps,
        refs,
        tests,
        context,
    ):
        command.add_argument(
            "--limit",
            type=bounded(100),
            default=12,
            help="maximum rows per result section",
        )
        command.add_argument(
            "--max-chars",
            type=bounded(20000, 128),
            default=6000,
            help="stdout character budget",
        )
        command.add_argument(
            "--json", action="store_true", help="emit structured rows as JSON"
        )
    return cli


def metadata(module: Module, symbol: Symbol, relevance: str = "", **fields) -> Row:
    detail = f"  {symbol.signature}" if symbol.signature else ""
    if symbol.doc:
        detail += f"  | {symbol.doc}"
    if relevance:
        detail += f"  [{relevance}]"
    return Row(
        f"{module.path}:{symbol.start}-{symbol.end}  {symbol.kind} {symbol.name}{detail}",
        path=module.path,
        start=symbol.start,
        end=symbol.end,
        kind=symbol.kind,
        name=symbol.name,
        signature=symbol.signature,
        doc=symbol.doc,
        relevance=relevance,
        **fields,
    )


def section(title: str, rows: Sequence[str], limit: int) -> list[str]:
    rendered = [
        Row(f"{title} ({len(rows)})", section=title, total=len(rows)),
        *rows[:limit],
    ]
    if len(rows) > limit:
        rendered.append(
            Row(
                f"... {len(rows) - limit} more",
                omitted=len(rows) - limit,
                truncated=True,
            )
        )
    return rendered


def overview(inventory: Inventory, limit: int) -> list[str]:
    modules = inventory.modules
    names = inventory.names
    production = {module.name for module in modules if not module.is_test}
    imports = {
        module.name: {
            target for item in module.imports for target in item.targets(names)
        }
        for module in modules
    }
    external = sorted(
        {
            item.base.partition(".")[0]
            for module in modules
            for item in module.imports
            if inventory.import_kind(item) == "external"
        }
    )
    return [
        f"{inventory.tracked_count} tracked paths; {len(modules)} Python modules; "
        f"{sum(len(module.symbols) - 1 for module in modules)} declarations",
        *section("Unavailable Python paths", inventory.unavailable, limit),
        *section(
            "Largest Python modules (physical lines)",
            [
                f"{module.line_count:>5}  {module.path}"
                for module in sorted(
                    modules, key=lambda module: (-module.line_count, module.path)
                )
            ],
            limit,
        ),
        *section(
            "Most branch points (AST count)",
            [
                f"{module.branches:>5}  {module.path}"
                for module in sorted(
                    modules, key=lambda module: (-module.branches, module.path)
                )
            ],
            limit,
        ),
        *section(
            "Resolved local imports",
            [
                f"{name} -> {', '.join(sorted(targets))}"
                for name, targets in imports.items()
                if targets
            ],
            limit,
        ),
        *section("External import roots", external, limit),
        *section(
            "Probable test relationships (test -> imported module)",
            [
                f"{module.path} -> {', '.join(sorted(imports[module.name] & production)) or '(none found)'}"
                for module in modules
                if module.is_test
            ],
            limit,
        ),
    ]


def module_at(inventory: Inventory, path: str) -> Module | None:
    relative = PurePosixPath(path.replace("\\", "/")).as_posix()
    return next(
        (module for module in inventory.modules if module.path == relative), None
    )


def outline(inventory: Inventory, path: str, limit: int) -> list[str]:
    module = module_at(inventory, path)
    if module is None:
        return []
    return [
        metadata(module, module.symbols[0]),
        f"{module.line_count} physical lines; {module.branches} branch points",
        *section(
            "Declarations",
            [metadata(module, symbol) for symbol in module.symbols[1:]],
            limit,
        ),
        *section("Imports", import_rows(inventory, module), limit),
    ]


def source_rows(
    root: Path, inventory: Inventory, ranges: Sequence[tuple[str, int, int]]
) -> list[str]:
    rows: list[str] = []
    covered: dict[str, set[int]] = {}
    snapshots: dict[str, list[str] | None] = {}
    for path, first, last in ranges:
        shown = covered.setdefault(path, set())
        requested = [line for line in range(first, last + 1) if line not in shown]
        if not requested:
            continue
        if path not in snapshots:
            try:
                snapshots[path] = source_lines(root, path, inventory.digests[path])
            except (OSError, ValueError):
                snapshots[path] = None
                rows.append(
                    Row(
                        f"Source unavailable for {path}; rerun the query",
                        path=path,
                        truncated=True,
                    )
                )
        lines = snapshots[path]
        if lines is None:
            continue
        rows.append(
            Row(f"Source {path}:{first}-{last}", path=path, start=first, end=last)
        )
        for line in requested:
            rows.append(
                Row(
                    f"{line:>5} | {lines[line - 1]}",
                    path=path,
                    line=line,
                    source=lines[line - 1],
                )
            )
        shown.update(requested)
    return rows


def excerpts(
    root: Path, inventory: Inventory, found: list[tuple[Module, Symbol]], max_lines: int
) -> list[str]:
    ranges = []
    omitted = []
    for module, symbol in found:
        first = max(symbol.start, 1)
        last = min(symbol.end, first + max_lines - 1)
        ranges.append((module.path, first, last))
        if last < symbol.end:
            count = symbol.end - last
            omitted.append(
                Row(
                    f"... {count} source lines omitted for {symbol.name} ({last + 1}-{symbol.end})",
                    path=module.path,
                    start=last + 1,
                    end=symbol.end,
                    omitted=count,
                    truncated=True,
                )
            )
    return [*source_rows(root, inventory, ranges), *omitted]


def matches(root: Path, inventory: Inventory, args: argparse.Namespace) -> list[str]:
    if args.command == "search":
        keyword = args.keyword.casefold()
        found = [
            (module, symbol)
            for module, symbol in declarations(inventory)
            if keyword in metadata(module, symbol).casefold()
        ]
    else:
        found = named(inventory, args.name)
    if not found:
        return []
    reason = (
        "keyword"
        if args.command == "search"
        else "qualified name"
        if found[0][1].name == args.name
        else "name suffix"
    )
    rows = section(
        "Matches",
        [metadata(module, symbol, reason) for module, symbol in found],
        args.limit,
    )
    if args.command == "symbol" and args.source:
        rows.extend(excerpts(root, inventory, found[: args.limit], args.max_lines))
    return rows


def import_rows(inventory: Inventory, module: Module) -> list[Row]:
    names = inventory.names
    return [
        Row(
            f"{module.path}:{item.line}  [{inventory.import_kind(item)}] {item.statement}",
            path=module.path,
            line=item.line,
            statement=item.statement,
            classification=inventory.import_kind(item),
            targets=sorted(item.targets(names)),
        )
        for item in sorted(module.imports, key=lambda item: item.line)
    ]


def dependency_rows(
    inventory: Inventory, modules: list[Module], depth: int
) -> list[Row]:
    return [
        metadata(
            module,
            module.symbols[0],
            f"local import distance {distance}",
            distance=distance,
        )
        for module, distance in dependencies(inventory, modules, depth)
    ]


def test_rows(inventory: Inventory, found: list[tuple[Module, Symbol]]) -> list[Row]:
    rows = []
    for module, line, reason, body in probable_tests(inventory, found):
        detail = (
            f"  {body.start}-{body.end} {body.name.rsplit('.', 1)[-1]}" if body else ""
        )
        location = (
            {"test": body.name, "start": body.start, "end": body.end} if body else {}
        )
        rows.append(
            Row(
                f"{module.path}:{line}  [probable: {reason}]{detail}",
                path=module.path,
                line=line,
                relevance=reason,
                **location,
            )
        )
    return rows


def context(root: Path, inventory: Inventory, args: argparse.Namespace) -> list[str]:
    candidates = named(inventory, args.name)
    if candidates:
        reason = (
            "qualified name" if candidates[0][1].name == args.name else "name suffix"
        )
        rows = [metadata(module, symbol, reason) for module, symbol in candidates]
    else:
        ranked = ranked_context(inventory, args.name)
        candidates = [(module, symbol) for module, symbol, _, _ in ranked]
        rows = [
            metadata(
                module, symbol, f"terms {', '.join(words)}", terms=words, score=score
            )
            for module, symbol, words, score in ranked
        ]
    if not candidates:
        return []
    seeds = candidates[: min(3, args.limit)]
    roots = [module for module, _ in seeds]
    result = [
        *section("Ranked declarations", rows, args.limit),
        *section(
            "Local imports from top declarations",
            dependency_rows(inventory, roots, args.depth),
            args.limit,
        ),
        *section(
            "Probable tests for top declarations",
            test_rows(inventory, seeds),
            args.limit,
        ),
    ]
    if args.source:
        result.extend(excerpts(root, inventory, seeds, args.max_lines))
    return result


def related(inventory: Inventory, args: argparse.Namespace) -> list[str]:
    found = named(inventory, args.name)
    if args.command == "dependencies":
        modules = [module for module, symbol in found if symbol.kind == "module"]
        if not modules:
            return []
        return [
            *section(
                "Imports",
                [row for module in modules for row in import_rows(inventory, module)],
                args.limit,
            ),
            *section(
                "Local import expansion",
                dependency_rows(inventory, modules, args.depth),
                args.limit,
            ),
        ]
    if not found:
        return []
    if args.command == "tests":
        return section("Probable tests", test_rows(inventory, found), args.limit)
    reference_rows = [
        Row(
            f"{module.path}:{line}  [{kind}] {symbol.name}",
            path=module.path,
            line=line,
            relevance=kind,
            target=symbol.name,
        )
        for target, symbol in found
        for module in inventory.modules
        for line, kind in sites(module, target, symbol)
    ]
    reference_rows.sort(
        key=lambda row: (
            row.fields["relevance"] != "static import",
            row.fields["path"],
            row.fields["line"],
            row.fields["target"],
        )
    )
    return section("References", reference_rows, args.limit)


def status(inventory: Inventory, limit: int) -> list[str]:
    result = dict(
        tracked=inventory.tracked_count,
        modules=len(inventory.modules),
        parsed=inventory.parsed,
        reused=inventory.reused,
        unavailable=len(inventory.unavailable),
        cache_available=inventory.cache_available,
    )
    return [
        Row(
            f"{result['tracked']} tracked; {result['modules']} indexed; {result['parsed']} parsed; "
            f"{result['reused']} reused; {result['unavailable']} unavailable; "
            f"cache {'available' if result['cache_available'] else 'unavailable'}",
            **result,
        ),
        *section("Unavailable Python paths", inventory.unavailable, limit),
    ]


def emit(rows: list[str], budget: int, structured: bool) -> None:
    if structured:
        records = [
            json.dumps(
                row.fields if isinstance(row, Row) else {"text": row},
                ensure_ascii=True,
                separators=(",", ":"),
            )
            for row in rows
        ]
        prefix = '{"rows":['
        truncated = any(
            isinstance(row, Row) and row.fields.get("truncated") for row in rows
        )
        suffix = f'],"truncated":{str(truncated).lower()}}}\n'
        if (
            len(prefix)
            + len(suffix)
            + sum(map(len, records))
            + max(0, len(records) - 1)
            > budget
        ):
            suffix = '],"truncated":true}\n'
            retained: list[str] = []
            remaining = budget - len(prefix) - len(suffix)
            for record in records:
                cost = len(record) + bool(retained)
                if cost > remaining:
                    break
                retained.append(record)
                remaining -= cost
            records = retained
        sys.stdout.write(prefix + ",".join(records) + suffix)
        return
    output = "\n".join(rows) + "\n"
    if len(output) > budget:
        suffix = "... output truncated\n"
        cutoff = output.rfind("\n", 0, budget - len(suffix))
        output = output[: cutoff + 1] + suffix
    sys.stdout.write(output)


def main() -> int:
    cli = parser()
    args = cli.parse_args()
    if any(
        not value.strip()
        for value in (getattr(args, "keyword", "-"), getattr(args, "name", "-"))
    ):
        cli.error("provide a nonempty search term or symbol name")
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(
            encoding="utf-8", errors="backslashreplace", newline="\n"
        )
    if args.command == "source" and not 0 <= args.end - args.start < 100:
        cli.error("source requires an ascending, inclusive range of at most 100 lines")
    try:
        root, inventory = scan(Path.cwd())
    except (OSError, subprocess.CalledProcessError):
        print(
            "Cannot enumerate Git-tracked paths. Run inside a Git worktree with Git available.",
            file=sys.stderr,
        )
        return 2
    if args.command == "build":
        rows = overview(inventory, args.limit)
    elif args.command == "status":
        rows = status(inventory, args.limit)
    elif args.command == "outline":
        rows = outline(inventory, args.path, args.limit)
    elif args.command == "source":
        module = module_at(inventory, args.path)
        if module is None:
            rows = []
        elif args.end > module.line_count:
            cli.error(f"{module.path} has {module.line_count} lines after refresh")
        else:
            rows = source_rows(root, inventory, [(module.path, args.start, args.end)])
    elif args.command in {"search", "symbol"}:
        rows = matches(root, inventory, args)
    elif args.command == "context":
        rows = context(root, inventory, args)
    else:
        rows = related(inventory, args)
    if not rows:
        print(
            "No match in available tracked Python source. Run build to see unavailable paths.",
            file=sys.stderr,
        )
        return 1
    emit(rows, args.max_chars, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
