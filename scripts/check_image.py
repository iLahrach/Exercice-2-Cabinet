"""Check the production filesystem without printing its contents."""

import os
from pathlib import Path

assert os.getuid() == 10001
root = Path("/app")
allowed = {
    "bilan-P01-v2.pdf",
    "bilan-P01-v3.pdf",
    "bilan-P01.pdf",
    "bilan-P02.pdf",
    "bilan-P03.pdf",
    "bilan-P04.pdf",
    "bilan-P05.pdf",
    "bilan-sans-identifiant.pdf",
    "ordonnance-P01-v2.pdf",
    "ordonnance-P01-v3.pdf",
    "ordonnance-P01.pdf",
    "ordonnance-P02.pdf",
    "ordonnance-P03.pdf",
    "ordonnance-P04.pdf",
    "ordonnance-P05.pdf",
}
assert {path.name for path in root.rglob("*.pdf")} == allowed
assert not any(
    path.name.startswith(".env")
    or path.name.startswith("test_")
    or path.suffix.lower() in {".db", ".sqlite", ".pem", ".key"}
    for path in root.rglob("*")
)
assert not (root / "cloud").exists()
assert not any(
    os.environ.get(key) for key in ("WHATSAPP_TOKEN", "META_APP_SECRET", "VERIFY_TOKEN")
)
