"""Refresh metadata from verified Git worktree snapshots."""

import hashlib
import io
import json
import os
import sys
import tempfile
import tokenize
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from .index import Import, Inventory, Module, Symbol, parse, source_path, tracked_paths

CACHE_NAME = ".code-index.json"
CACHE_VERSION = [1, *sys.version_info[:3]]


def snapshot(root: Path, path: PurePosixPath) -> tuple[bytes, str]:
    raw = source_path(root, path).read_bytes()
    return raw, hashlib.sha256(raw).hexdigest()


def decode(raw: bytes) -> str:
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    return raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")


def source_lines(root: Path, path: str, digest: str) -> list[str]:
    raw, current = snapshot(root, PurePosixPath(path))
    if current != digest:
        raise ValueError("source changed after refresh")
    return decode(raw).split("\n")


def read_cache(path: Path) -> dict:
    try:
        if path.is_symlink() or path.is_junction():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] == CACHE_VERSION and isinstance(data["files"], dict):
            return data["files"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def restore(entry: dict | None, path: str, digest: str) -> Module | None:
    try:
        if (
            entry is None
            or entry["digest"] != digest
            or entry["metadata"]["path"] != path
        ):
            return None
        metadata = dict(entry["metadata"])
        metadata["symbols"] = [Symbol(**symbol) for symbol in metadata["symbols"]]
        metadata["imports"] = [Import(**item) for item in metadata["imports"]]
        module = Module(**metadata)
        if (
            module.symbols[0].kind != "module"
            or module.symbols[0].end != module.line_count
            or any(
                not 0 <= symbol.start <= symbol.end <= module.line_count
                for symbol in module.symbols
            )
        ):
            return None
        return module
    except (IndexError, KeyError, TypeError):
        return None


def write_cache(path: Path, entries: dict) -> bool:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".code-index-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(
                json.dumps(
                    {"version": CACHE_VERSION, "files": entries}, separators=(",", ":")
                ).encode()
            )
        os.replace(temporary, path)
        return True
    except OSError:
        return False
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def scan(cwd: Path) -> tuple[Path, Inventory]:
    root, tracked_count, paths = tracked_paths(cwd)
    inventory = Inventory(tracked_count, [], [])
    cache = root / CACHE_NAME
    previous = read_cache(cache)
    entries = {}
    for path in paths:
        name = path.as_posix()
        try:
            raw, digest = snapshot(root, path)
            entry = previous.get(name)
            module = restore(entry, name, digest)
            if module is None:
                module = parse(path, decode(raw))
                entry = {"digest": digest, "metadata": asdict(module)}
                inventory.parsed += 1
            else:
                inventory.reused += 1
            entries[name] = entry
            inventory.digests[name] = digest
            inventory.modules.append(module)
        except (OSError, ValueError, SyntaxError, tokenize.TokenError) as error:
            reason = (
                f" line {error.lineno}"
                if isinstance(error, SyntaxError) and error.lineno
                else ""
            )
            inventory.unavailable.append(f"{path} ({type(error).__name__}{reason})")
    inventory.cache_available = (
        entries == previous
        and cache.is_file()
        and not cache.is_symlink()
        and not cache.is_junction()
    ) or write_cache(cache, entries)
    return root, inventory
