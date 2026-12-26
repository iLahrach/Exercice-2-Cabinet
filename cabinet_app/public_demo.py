"""Public simulation entry point. Never connect this app to the live volume."""

import os
import re

from starlette.responses import HTMLResponse, Response

from .dashboard import ASSETS, UI_PORT
from .dashboard import app as dashboard

HOST = os.environ["CABINET_DEMO_HOST"]
if not re.fullmatch(r"[a-z0-9-]+\.trycloudflare\.com", HOST):
    raise ValueError("A Cloudflare Quick Tunnel hostname is required")


async def app(scope, receive, send):
    if scope["type"] != "http":
        await dashboard(scope, receive, send)
        return
    headers = dict(scope["headers"])
    path, method = scope["path"], scope["method"]
    allowed = (method == "GET" and path in ("/", "/style.css", "/ui.js")) or (
        method == "POST" and path == "/api/simulation"
    )
    if (
        headers.get(b"host") != HOST.encode()
        or not allowed
        or (method == "POST" and headers.get(b"origin") != ("https://" + HOST).encode())
    ):
        await Response(status_code=403)(scope, receive, send)
        return
    if path == "/":
        html = (ASSETS / "index.html").read_text(encoding="utf-8")
        html = html.replace('<button id="live">', '<button id="live" hidden>')
        html = html.replace(
            '<main class="wrap">',
            '<main class="wrap"><p role="note">Démonstration publique partagée. '
            "Utilisez uniquement des données fictives. Aucun envoi WhatsApp réel.</p>",
        )
        await HTMLResponse(html, headers={"Cache-Control": "no-store"})(
            scope, receive, send
        )
        return
    if path == "/ui.js":
        script = (
            (ASSETS / "ui.js")
            .read_text(encoding="utf-8")
            .replace(
                "Les essais restent sur cet ordinateur",
                "Les essais sont partagés sur le serveur",
            )
        )
        await Response(script, media_type="application/javascript")(
            scope, receive, send
        )
        return
    # The private dashboard validates its loopback host and origin. Rewrite them
    # only after validating the public request above.
    local = f"127.0.0.1:{UI_PORT}".encode()
    forwarded = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"origin")]
    forwarded.append((b"host", local))
    if method == "POST":
        forwarded.append((b"origin", b"http://" + local))
    await dashboard(dict(scope, headers=forwarded), receive, send)
